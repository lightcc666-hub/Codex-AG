"""Finite shared research budgets. Historical evidence never grants execution authority."""
from __future__ import annotations

import json
from typing import Literal
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator
from .core import database, digest, now, require_running
from . import research_governance as governance
from .comparison_evaluation import BootstrapSpec
from .portfolio_research import read_object

router = APIRouter()
SCHEMA = 'research-campaign-v1'
MAX_ROWS = 10000
MAX_BYTES = 16 * 1024 * 1024
Family = Literal['COMPARISON', 'WALKFORWARD']
KINDS = {'COMPARISON': 'comparison', 'WALKFORWARD': 'wf_plan'}
UNITS = ('logical_runs', 'candidate_fits', 'comparison_arms', 'reproductions')
ACTIVE = {'QUEUED', 'RUNNING', 'CANCEL_REQUESTED', 'BUDGET_BLOCKED'}
TERMINAL = {'SUCCEEDED', 'FAILED', 'CANCELLED'}


def fail(code, message='研究集合校验未通过', status=409):
    raise HTTPException(status, {'code': code, 'message': message})


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


class CampaignBinding(Strict):
    campaign_id: str = Field(pattern=r'^rc_[a-f0-9]{24}$')
    campaign_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    member_id: str = Field(pattern=r'^[A-Za-z0-9_-]{1,64}$')


class Member(Strict):
    member_id: str = Field(pattern=r'^[A-Za-z0-9_-]{1,64}$')
    name: str = Field(min_length=1, max_length=120)
    family: Family


class Budget(Strict):
    logical_runs: int = Field(strict=True, ge=1, le=10000)
    candidate_fits: int = Field(strict=True, ge=0, le=10000)
    comparison_arms: int = Field(strict=True, ge=0, le=10000)
    reproductions: int = Field(strict=True, ge=0, le=10000)


class CampaignInput(Strict):
    name: str = Field(min_length=1, max_length=120)
    question: str = Field(min_length=1, max_length=2000)
    dataset_id: str = Field(pattern=r'^ds_[a-f0-9]{24}$')
    horizon: int = Field(strict=True, ge=1, le=10)
    members: list[Member] = Field(min_length=1, max_length=8)
    budget: Budget
    uncertainty: BootstrapSpec = Field(default_factory=lambda: BootstrapSpec(
        method='PAIRED_CIRCULAR_MOVING_BLOCK', block_length=5, repetitions=200,
        seed=17, confidence='0.95', minimum_sessions=20))

    @model_validator(mode='after')
    def unique_members(self):
        if len({m.member_id for m in self.members}) != len(self.members):
            raise ValueError('members must be unique')
        if not self.name.strip() or not self.question.strip():
            raise ValueError('name and question must be meaningful')
        return self


class RegisterInput(CampaignInput):
    expected_preview_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')


class VerifyInput(Strict):
    snapshot: dict
    expected_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    canonical_snapshot_json: str | None = Field(default=None, max_length=MAX_BYTES)


def _zero():
    return {key: 0 for key in UNITS}


def _bounded(value):
    if len(json.dumps(value, ensure_ascii=False, allow_nan=False).encode()) > MAX_BYTES:
        fail('CAMPAIGN_BYTE_LIMIT', status=413)
    return value


def _scope(content_hash, horizon):
    return {'dataset_content_sha256': content_hash, 'horizon': horizon}


def _identifier(scope):
    return 'rc_' + digest(scope)[:24]


def _plan_scope(family, manifest):
    content = manifest['content']
    horizon = (content['common_conditions']['label_definition']['horizon'] if family == 'COMPARISON'
               else content['config']['model']['horizon'])
    return _scope(content['input_hashes']['dataset_content'], horizon)


def _charge(family, manifest, run_kind):
    if family == 'COMPARISON' and run_kind in {'PRIMARY', 'REPRODUCE'}:
        return {'logical_runs': 1, 'candidate_fits': 0, 'comparison_arms': 35 if manifest['content']['config'].get('execution_stress') else 5,
                'reproductions': int(run_kind == 'REPRODUCE')}
    if family == 'WALKFORWARD' and run_kind == 'DEVELOPMENT':
        config = manifest['content']['config']
        return {'logical_runs': 1, 'candidate_fits': len(config['plan']['folds']) * len(config['model']['candidate_alphas']),
                'comparison_arms': 0, 'reproductions': 0}
    fail('CAMPAIGN_RUN_KIND')


def _read(c, identifier):
    if c.execute('SELECT COUNT(*) FROM research_governance_events WHERE owner_id=?', (identifier,)).fetchone()[0] > MAX_ROWS:
        fail('CAMPAIGN_ROW_LIMIT')
    protocol, events = governance._read(c, identifier)
    if protocol.get('schema_version') != SCHEMA or protocol['owner_id'] != _identifier(protocol['scope']):
        fail('CAMPAIGN_PROTOCOL_INTEGRITY')
    _derive(protocol, events)
    return protocol, events


def _exists(c, scope):
    identifier = _identifier(scope)
    row = c.execute('SELECT owner_id FROM research_governance_protocols WHERE owner_id=?', (identifier,)).fetchone()
    if row:
        protocol, events = _read(c, identifier)
        if protocol['scope'] != scope:
            fail('CAMPAIGN_SCOPE_COLLISION')
        return protocol, events
    return None


def _append(c, protocol, events, request, key):
    if len(events) >= MAX_ROWS:
        fail('CAMPAIGN_ROW_LIMIT')
    return governance._append(c, protocol, events, request, key)


def _derive(protocol, events):
    """Pure, exhaustive accounting, also used by offline verification."""
    spec = CampaignInput.model_validate(protocol['spec']).model_dump(mode='json')
    if protocol['owner_id'] != _identifier(protocol['scope']):
        fail('CAMPAIGN_SCOPE_IDENTITY')
    if protocol['scope']['horizon'] != spec['horizon']:
        fail('CAMPAIGN_SCOPE_IDENTITY')
    members = {m['member_id']: {**m, 'binding': None, 'attempts': []} for m in spec['members']}
    used = _zero()
    source = protocol['dataset_evidence']
    if source['id'] != spec['dataset_id'] or source['content_sha256'] != protocol['scope']['dataset_content_sha256']:
        fail('CAMPAIGN_DATASET_IDENTITY')
    legacy_plans = {}
    for item in protocol['legacy_plans']:
        manifest = item['manifest']
        if digest(manifest['content']) != manifest['content_sha256'] or manifest['id'] != item['plan_id'] or _plan_scope(item['family'], manifest) != protocol['scope']:
            fail('CAMPAIGN_LEGACY_INTEGRITY')
        if manifest['id'] != 'pf_' + KINDS[item['family']] + '_' + manifest['content_sha256'][:24] or item['plan_id'] in legacy_plans:
            fail('CAMPAIGN_LEGACY_INTEGRITY')
        legacy_plans[item['plan_id']] = item
    legacy = protocol['legacy_attempts']
    if len(legacy) > MAX_ROWS or len({a['job_id'] for a in legacy}) != len(legacy):
        fail('CAMPAIGN_LEGACY_INTEGRITY')
    for attempt in legacy:
        plan = legacy_plans.get(attempt['plan_id'])
        if plan is None or plan['family'] != attempt['family'] or plan['manifest']['content_sha256'] != attempt['manifest_sha256'] or attempt['charge'] != _charge(attempt['family'], plan['manifest'], attempt['run_kind']) or attempt['status'] not in TERMINAL:
            fail('CAMPAIGN_LEGACY_INTEGRITY')
        for unit in UNITS:
            value = attempt['charge'][unit]
            if type(value) is not int or value < 0:
                fail('CAMPAIGN_LEGACY_INTEGRITY')
            used[unit] += value
    if used != protocol['initial_usage']:
        fail('CAMPAIGN_LEGACY_INTEGRITY')
    reservations = {}
    physical = 0
    previous = protocol['sha256']
    keys = set()
    for index, event in enumerate(events, 1):
        clean = {k: v for k, v in event.items() if k != 'sha256'}
        if (event['owner_id'] != protocol['owner_id'] or event['sequence'] != index
                or event['previous_sha256'] != previous or digest(clean) != event['sha256']
                or event['idempotency_key'] in keys):
            fail('CAMPAIGN_EVENT_INTEGRITY')
        previous = event['sha256']; keys.add(event['idempotency_key'])
        request = event['request']; kind = request.get('kind')
        if kind == 'BIND':
            member = members.get(request['member_id'])
            if member is None or member['family'] != request['family'] or member['binding'] is not None or reservations:
                fail('CAMPAIGN_BINDING_INTEGRITY')
            manifest = request['manifest']
            if digest(manifest['content']) != manifest['content_sha256'] or _plan_scope(member['family'], manifest) != protocol['scope']:
                fail('CAMPAIGN_BINDING_INTEGRITY')
            expected_id = 'pf_' + KINDS[member['family']] + '_' + manifest['content_sha256'][:24]
            if manifest['id'] != expected_id:
                fail('CAMPAIGN_BINDING_INTEGRITY')
            binding = manifest['content']['config'].get('campaign')
            if binding != {'campaign_id': protocol['owner_id'], 'campaign_sha256': protocol['sha256'], 'member_id': request['member_id']}:
                fail('CAMPAIGN_BINDING_INTEGRITY')
            member['binding'] = {'plan_id': manifest['id'], 'manifest_sha256': manifest['content_sha256'], 'manifest': manifest}
        elif kind == 'RESERVE':
            token = request['token']; member = members.get(token['member_id'])
            if any(m['binding'] is None for m in members.values()):
                fail('CAMPAIGN_MEMBERS_UNBOUND')
            if member is None or token['family'] != member['family'] or token['plan_id'] != member['binding']['plan_id'] or token['manifest_sha256'] != member['binding']['manifest_sha256']:
                fail('CAMPAIGN_RESERVATION_INTEGRITY')
            if (token['campaign_id'] != protocol['owner_id'] or token['campaign_sha256'] != protocol['sha256']
                    or token['head_sha256'] != event['previous_sha256']):
                fail('CAMPAIGN_RESERVATION_INTEGRITY')
            charge = _charge(member['family'], member['binding']['manifest'], token['run_kind'])
            if token['charge'] != charge or request['job_id'] in reservations:
                fail('CAMPAIGN_RESERVATION_INTEGRITY')
            earlier = member['attempts']
            if token['run_kind'] in {'PRIMARY', 'DEVELOPMENT'} and earlier:
                fail('CAMPAIGN_DUPLICATE_PRIMARY')
            if token['run_kind'] == 'REPRODUCE' and not any(a['status'] == 'SUCCEEDED' for a in earlier):
                fail('CAMPAIGN_REPRODUCE_REQUIRES_REPORT')
            for unit in UNITS: used[unit] += charge[unit]
            attempt = {'job_id': request['job_id'], 'token': token, 'status': 'QUEUED', 'attempt': 0,
                       'fence': 0, 'error': None, 'state_history': [], 'reservation_sha256': event['sha256']}
            reservations[request['job_id']] = attempt
            member['attempts'].append(attempt)
        elif kind == 'STATE':
            attempt = reservations.get(request['job_id'])
            if attempt is None: fail('CAMPAIGN_STATE_WITHOUT_RESERVATION')
            state = request['state']
            if state['status'] not in ACTIVE | TERMINAL or any(type(state[k]) is not int or state[k] < 0 for k in ('attempt', 'fence')):
                fail('CAMPAIGN_STATE_INTEGRITY')
            allowed = {'QUEUED': {'RUNNING', 'CANCELLED'}, 'RUNNING': {'CANCEL_REQUESTED', 'QUEUED', 'SUCCEEDED', 'FAILED', 'CANCELLED'}, 'CANCEL_REQUESTED': {'CANCELLED'}}
            if state['status'] not in allowed.get(attempt['status'], set()):
                fail('CAMPAIGN_STATE_TRANSITION')
            increment = 1 if state['status'] == 'RUNNING' else 0
            if state['attempt'] != attempt['attempt'] + increment or state['fence'] != attempt['fence'] + increment:
                fail('CAMPAIGN_STATE_REGRESSION')
            physical += state['attempt'] - attempt['attempt']
            attempt.update(state); attempt['state_history'].append(state)
        else:
            fail('CAMPAIGN_EVENT_KIND')
    if any(used[k] > spec['budget'][k] for k in UNITS):
        fail('CAMPAIGN_BUDGET_EXHAUSTED', '已达到共享预算；失败与取消不退额度')
    return {'budget': spec['budget'], 'used': used, 'remaining': {k: spec['budget'][k] - used[k] for k in UNITS},
            'members': list(members.values()), 'hypothesis_count': sum(3 if m['family'] == 'COMPARISON' else 1 for m in spec['members']),
            'all_members_bound': all(m['binding'] is not None for m in members.values()),
            'physical_attempts_since_registration': physical, 'completed_candidate_fits': None,
            'completed_candidate_fits_status': 'UNKNOWN_NO_PER_FIT_COMPLETION_LEDGER',
            'external_search_history': 'UNKNOWN', 'cross_revision_search_history': 'UNKNOWN',
            'historical_claim': 'POST_HOC_TRANSFER', 'decision': 'INCONCLUSIVE',
            'reason_codes': ['NO_VALIDATED_SIGNIFICANCE_TEST', 'REAL_DATA_AND_FORWARD_EFFECTIVENESS_NOT_ESTABLISHED'],
            'live_authorized': False, 'promotion_authorized': False,
            'event_head_sha256': previous}


def _legacy(c, var, scope):
    rows = c.execute("SELECT id,kind FROM portfolio_objects WHERE kind IN ('comparison','wf_plan') ORDER BY id").fetchall()
    if len(rows) > MAX_ROWS: fail('CAMPAIGN_ROW_LIMIT')
    attempts = []
    plans = []
    for row in rows:
        family = 'COMPARISON' if row['kind'] == 'comparison' else 'WALKFORWARD'
        manifest = read_object(var, row['id'], row['kind'])
        if _plan_scope(family, manifest) != scope: continue
        plans.append({'family': family, 'plan_id': manifest['id'], 'manifest_sha256': manifest['content_sha256'], 'manifest': {k: manifest[k] for k in ('id', 'kind', 'content_sha256', 'content')}})
        if family == 'COMPARISON':
            runs = c.execute('SELECT r.job_id,r.run_kind,j.status,j.attempt,j.fence FROM comparison_runs r LEFT JOIN jobs j ON j.id=r.job_id WHERE comparison_id=? ORDER BY attempt_no', (row['id'],)).fetchall()
        else:
            runs = c.execute("SELECT r.job_id,r.phase AS run_kind,j.status,j.attempt,j.fence FROM walkforward_runs r LEFT JOIN jobs j ON j.id=r.job_id WHERE plan_id=? AND phase='DEVELOPMENT'", (row['id'],)).fetchall()
        for run in runs:
            if run['status'] is None: fail('CAMPAIGN_LEGACY_JOB_MISSING')
            attempts.append({**dict(run), 'family': family, 'plan_id': manifest['id'],
                             'manifest_sha256': manifest['content_sha256'], 'charge': _charge(family, manifest, run['run_kind'])})
    if len(attempts) > MAX_ROWS: fail('CAMPAIGN_ROW_LIMIT')
    return plans, attempts


def _preview(c, var, body):
    from .data import get_dataset_manifest
    from .data_withdrawals import assert_dataset_active
    assert_dataset_active(var, body.dataset_id)
    meta = get_dataset_manifest(var, body.dataset_id)
    scope = _scope(meta['content_sha256'], body.horizon)
    plans, attempts = _legacy(c, var, scope)
    used = {unit: sum(a['charge'][unit] for a in attempts) for unit in UNITS}
    existing = _exists(c, scope)
    value = {'scope': scope, 'campaign_id': _identifier(scope), 'spec': body.model_dump(mode='json'),
             'initial_usage': used, 'legacy_attempts': attempts, 'legacy_plans': plans,
             'dataset_evidence': {'id': meta['id'], 'content_sha256': meta['content_sha256'], 'file_sha256': meta['sha256'], 'synthetic': meta['synthetic']},
             'existing_campaign_id': existing[0]['owner_id'] if existing else None,
             'active_legacy_jobs': [a['job_id'] for a in attempts if a['status'] in ACTIVE],
             'external_search_history': 'UNKNOWN', 'historical_claim': 'POST_HOC_TRANSFER'}
    return {**value, 'preview_sha256': digest(value)}


def _owner(request):
    if getattr(request.state, 'actor', None) != 'owner': fail('CAMPAIGN_OWNER_REQUIRED', status=403)


@router.post('/research-campaigns/preview')
def preview(body: CampaignInput, request: Request):
    with database(request.app.state.var_dir) as c:
        return _bounded(_preview(c, request.app.state.var_dir, body))


@router.post('/research-campaigns', status_code=201)
def register(body: RegisterInput, request: Request):
    _owner(request)
    var = request.app.state.var_dir; require_running(var)
    spec = CampaignInput.model_validate(body.model_dump(exclude={'expected_preview_sha256'}))
    with database(var) as c:
        value = _preview(c, var, spec)
        if value['existing_campaign_id']: fail('CAMPAIGN_SCOPE_ALREADY_REGISTERED', '相同数据内容与标签期限已有共享预算，不能改名重置')
        if value['preview_sha256'] != body.expected_preview_sha256: fail('CAMPAIGN_PREVIEW_CHANGED')
        if value['active_legacy_jobs']: fail('CAMPAIGN_LEGACY_ACTIVE', '等待既有任务结束，不能追认运行中研究为预登记')
        if any(value['initial_usage'][k] > spec.budget.model_dump()[k] for k in UNITS): fail('CAMPAIGN_BUDGET_BELOW_HISTORY')
        protocol = {'schema_version': SCHEMA, 'owner_id': value['campaign_id'], 'scope': value['scope'],
                    'spec': value['spec'], 'registered_at': now(), 'initial_usage': value['initial_usage'],
                    'legacy_attempts': value['legacy_attempts'], 'legacy_plans': value['legacy_plans'],
                    'dataset_evidence': value['dataset_evidence'],
                    'historical_claim': 'POST_HOC_TRANSFER', 'external_search_history': 'UNKNOWN'}
        c.execute('INSERT INTO research_governance_protocols VALUES(?,?,?)',
                  (protocol['owner_id'], json.dumps(protocol, ensure_ascii=False), digest(protocol)))
    return campaign_detail(protocol['owner_id'], request)


def bind_plan(c, var, family, manifest, binding):
    scope = _plan_scope(family, manifest); found = _exists(c, scope)
    if binding is None:
        if found: fail('CAMPAIGN_BINDING_REQUIRED', '该数据与期限已有集合，计划必须绑定固定成员')
        return None
    binding = CampaignBinding.model_validate(binding).model_dump(mode='json')
    if not found or found[0]['owner_id'] != binding['campaign_id'] or found[0]['sha256'] != binding['campaign_sha256']:
        fail('CAMPAIGN_BINDING_IDENTITY')
    protocol, events = found
    summary = _derive(protocol, events)
    member = next((m for m in summary['members'] if m['member_id'] == binding['member_id']), None)
    if member is None or member['family'] != family: fail('CAMPAIGN_MEMBER_FAMILY')
    request = {'kind': 'BIND', 'member_id': binding['member_id'], 'family': family,
               'manifest': {k: manifest[k] for k in ('id', 'kind', 'content_sha256', 'content')}}
    old = next((e for e in events if e['idempotency_key'] == 'bind:' + binding['member_id']), None)
    if old:
        if old['request'] != request: fail('CAMPAIGN_MEMBER_ALREADY_BOUND')
        return old
    if any(e['request']['kind'] == 'RESERVE' for e in events): fail('CAMPAIGN_FAMILY_FROZEN')
    event = _append(c, protocol, events, request, 'bind:' + binding['member_id'])
    _derive(protocol, events + [event])
    return event


def prepare_run(c, var, family, manifest, run_kind):
    if family == 'WALKFORWARD' and run_kind == 'FINAL': return None
    found = _exists(c, _plan_scope(family, manifest))
    binding = manifest['content']['config'].get('campaign')
    if not found:
        if binding: fail('CAMPAIGN_BINDING_IDENTITY')
        return None
    if not binding: fail('CAMPAIGN_BINDING_REQUIRED', '旧未绑定计划不能绕过已登记的共享预算')
    protocol, events = found; summary = _derive(protocol, events)
    if binding['campaign_id'] != protocol['owner_id'] or binding['campaign_sha256'] != protocol['sha256']: fail('CAMPAIGN_BINDING_IDENTITY')
    member = next((m for m in summary['members'] if m['member_id'] == binding['member_id']), None)
    if member is None or member['family'] != family or member['binding'] is None or member['binding']['plan_id'] != manifest['id'] or member['binding']['manifest_sha256'] != manifest['content_sha256']:
        fail('CAMPAIGN_BINDING_IDENTITY')
    if not summary['all_members_bound']: fail('CAMPAIGN_MEMBERS_UNBOUND', '固定集合全体实际计划绑定后才可运行')
    charge = _charge(family, manifest, run_kind)
    if any(charge[k] > summary['remaining'][k] for k in UNITS): fail('CAMPAIGN_BUDGET_EXHAUSTED', '失败、取消与历史尝试仍计入共享预算')
    return {'campaign_id': protocol['owner_id'], 'campaign_sha256': protocol['sha256'],
            'member_id': binding['member_id'], 'family': family, 'plan_id': manifest['id'],
            'manifest_sha256': manifest['content_sha256'], 'run_kind': run_kind, 'charge': charge,
            'head_sha256': summary['event_head_sha256']}


def commit_run(c, var, token, job_id):
    if token is None: return None
    protocol, events = _read(c, token['campaign_id'])
    row = c.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
    if row is None or json.loads(row['payload']).get('campaign_reservation') != token: fail('CAMPAIGN_JOB_BINDING')
    payload = json.loads(row['payload'])
    expected_kind = 'portfolio_comparison' if token['family'] == 'COMPARISON' else 'walkforward_development'
    source_key = 'comparison_id' if token['family'] == 'COMPARISON' else 'plan_id'
    run_key = 'run_kind' if token['family'] == 'COMPARISON' else 'phase'
    if row['kind'] != expected_kind or payload.get(source_key) != token['plan_id'] or payload.get(run_key) != token['run_kind'] or row['status'] != 'QUEUED' or row['attempt'] != 0 or row['fence'] != 0:
        fail('CAMPAIGN_JOB_BINDING')
    request = {'kind': 'RESERVE', 'job_id': job_id, 'token': token}
    old = next((e for e in events if e['idempotency_key'] == 'reserve:' + job_id), None)
    if old:
        if old['request'] != request: fail('CAMPAIGN_JOB_BINDING')
        return old
    event = _append(c, protocol, events, request, 'reserve:' + job_id)
    _derive(protocol, events + [event])
    return event


def record_job_state(c, var, job_id):
    row = c.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
    if row is None: fail('CAMPAIGN_JOB_MISSING')
    payload = json.loads(row['payload']); token = payload.get('campaign_reservation')
    if token is None: return
    protocol, events = _read(c, token['campaign_id'])
    reservation = next((e for e in events if e['request']['kind'] == 'RESERVE' and e['request']['job_id'] == job_id), None)
    if reservation is None or reservation['request']['token'] != token: fail('CAMPAIGN_JOB_BINDING')
    state = {'status': row['status'], 'attempt': row['attempt'], 'fence': row['fence'], 'error': row['error']}
    request = {'kind': 'STATE', 'job_id': job_id, 'state': state}
    key = 'state:' + job_id + ':' + digest(state)
    event = _append(c, protocol, events, request, key)
    if event['sequence'] > len(events): _derive(protocol, events + [event])


def verify_run(var, family, manifest, payload, job_id=None):
    if family == 'WALKFORWARD' and payload.get('phase') == 'FINAL':
        if payload.get('campaign_reservation') is not None: fail('CAMPAIGN_FINAL_EXCLUDED')
        return
    with database(var) as c:
        found = _exists(c, _plan_scope(family, manifest)); token = payload.get('campaign_reservation')
        if not found:
            if token or manifest['content']['config'].get('campaign'): fail('CAMPAIGN_BINDING_IDENTITY')
            return
        if token is None: fail('CAMPAIGN_BINDING_REQUIRED')
        protocol, events = found
        reservation = next((e['request'] for e in events if e['request']['kind'] == 'RESERVE' and e['request']['token'] == token), None)
        if reservation is None or (job_id is not None and reservation['job_id'] != job_id): fail('CAMPAIGN_JOB_BINDING')
        row = c.execute('SELECT * FROM jobs WHERE id=?', (reservation['job_id'],)).fetchone()
        if row is None or json.loads(row['payload']) != payload: fail('CAMPAIGN_JOB_BINDING')
        if token['plan_id'] != manifest['id'] or token['manifest_sha256'] != manifest['content_sha256'] or token['family'] != family:
            fail('CAMPAIGN_BINDING_IDENTITY')


def plan_status(var, family, manifest):
    with database(var) as c:
        found = _exists(c, _plan_scope(family, manifest))
        if not found: return {'status': 'UNREGISTERED', 'external_search_history': 'UNKNOWN', 'live_authorized': False}
        protocol, events = found
        summary = _derive(protocol, events)
        return {'status': 'BOUND' if manifest['content']['config'].get('campaign') else 'BINDING_REQUIRED',
                'campaign_id': protocol['owner_id'], 'campaign_sha256': protocol['sha256'],
                'summary': summary}


@router.get('/research-campaigns')
def campaigns(request: Request):
    with database(request.app.state.var_dir) as c:
        ids = [r[0] for r in c.execute("SELECT owner_id FROM research_governance_protocols WHERE owner_id GLOB 'rc_*' ORDER BY owner_id")]
        if len(ids) > 1000: fail('CAMPAIGN_ROW_LIMIT')
    return _bounded({'items': [campaign_detail(identifier, request) for identifier in ids]})


@router.get('/research-campaigns/{identifier}')
def campaign_detail(identifier: str, request: Request):
    var = request.app.state.var_dir
    from .data_withdrawals import impact_overlay
    snapshot = _snapshot(var, identifier)
    return _bounded(impact_overlay(var, {'id': identifier, 'protocol': snapshot['protocol'], 'events': snapshot['events'],
                    'summary': snapshot['summary'], 'comparison': snapshot['comparison'],
                    'current_eligibility_scope': 'READ_AFTER_ATOMIC_HISTORICAL_SNAPSHOT_NOT_SAME_TIME_AUTHORIZATION'}, [snapshot['protocol']['spec']['dataset_id']]))


def _snapshot(var, identifier):
    with database(var) as c:
        protocol, events = _read(c, identifier)
        summary = _derive(protocol, events)
        reports = []
        for member in summary['members']:
            for attempt in member['attempts']:
                if member['family'] == 'COMPARISON':
                    row = c.execute('SELECT report_id FROM comparison_reports WHERE job_id=?', (attempt['job_id'],)).fetchone()
                else:
                    row = c.execute("SELECT report_id FROM walkforward_reports WHERE job_id=? AND phase='DEVELOPMENT'", (attempt['job_id'],)).fetchone()
                if row:
                    obj = read_object(var, row[0])
                    reports.append({'member_id': member['member_id'], 'job_id': attempt['job_id'],
                                    'report': {k: obj[k] for k in ('id', 'kind', 'content_sha256', 'content')}})
        _validate_reports(summary, reports)
        from .research_campaign_statistics import evaluate
        return {'schema_version': SCHEMA, 'protocol': protocol, 'events': events, 'summary': summary,
                'comparison': evaluate(protocol, summary, reports),
                'reports': reports, 'scope': 'HISTORICAL_ACCOUNTING_NOT_ORIGINAL_EXPERIMENT_REEXECUTION',
                'current_authority_restored': False}


@router.get('/research-campaigns/{identifier}/bundle')
def bundle(identifier: str, request: Request):
    snapshot = _snapshot(request.app.state.var_dir, identifier)
    return _bounded({'snapshot': snapshot, 'expected_sha256': digest(snapshot),
                     'canonical_snapshot_json': json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)})


def _validate_report_structure(family, manifest, content):
    """Verify declared structural coverage, not rerun training or ledger valuation."""
    if family == 'COMPARISON':
        from .comparison_engine import ARM_IDS, NONE
        from .portfolio_engine import ExitPolicy
        arms = content['arms']
        if [a['arm_id'] for a in arms] != list(ARM_IDS) or manifest['common_conditions']['arm_ids'] != list(ARM_IDS):
            fail('CAMPAIGN_REPORT_ARM_COVERAGE')
        policies = {p['kind']: p for p in manifest['config']['exit_policies']}
        expected = {'candidate_max_holding': policies['MAX_HOLDING_SESSIONS'], 'candidate_drawdown': policies['UNIT_NAV_DRAWDOWN']}
        for arm in arms:
            policy = ExitPolicy.model_validate(expected.get(arm['arm_id'], NONE)).model_dump(mode='json')
            if arm['exit_policy'] != policy or arm['status'] not in {'COMPLETED', 'FAILED'}:
                fail('CAMPAIGN_REPORT_ARM_IDENTITY')
        if manifest['config'].get('execution_stress'):
            from .comparison_research import validate_complete_stress
            matrix=content.get('execution_stress');validate_complete_stress(matrix)
            if matrix['cases'][0]['arms']!=arms or matrix['cases'][0]['comparison']!=content['comparison']:
                fail('CAMPAIGN_REPORT_ARM_IDENTITY')
            if content.get('economic_sha256')!=digest({'arms':arms,'comparison':content['comparison'],'execution_stress':matrix}):
                fail('CAMPAIGN_REPORT_INTEGRITY')
        if content['common_conditions'] != manifest['common_conditions']:
            fail('CAMPAIGN_REPORT_ARM_IDENTITY')
        return
    definitions = manifest['config']['plan']['folds']
    folds = content['folds']
    if [f['fold_id'] for f in folds] != [f['fold_id'] for f in definitions]:
        fail('CAMPAIGN_REPORT_FOLD_COVERAGE')
    axis = manifest['session_dates']; universe = set(manifest['universe'])
    for fold, definition in zip(folds, definitions):
        if fold['definition'] != definition or fold['status'] not in {'COMPLETED', 'INSUFFICIENT_EVIDENCE'}:
            fail('CAMPAIGN_REPORT_FOLD_IDENTITY')
        if set(fold['partitions']) != {'train', 'validation', 'test'}:
            fail('CAMPAIGN_REPORT_PARTITION_COVERAGE')
        for name in ('train', 'validation', 'test'):
            part = fold['partitions'][name]; span = definition[name]
            samples = part['samples']; exclusions = part['exclusions']
            if part['range'] != span or part['count'] != len(samples) or part['samples_sha256'] != digest(samples):
                fail('CAMPAIGN_REPORT_PARTITION_IDENTITY')
            expected_axis = {(day, symbol) for day in axis if span['start'] <= day <= span['end'] for symbol in universe}
            observed = [(x['date'], x['symbol']) for x in samples + exclusions]
            if len(observed) != len(set(observed)) or set(observed) != expected_axis:
                fail('CAMPAIGN_REPORT_SAMPLE_COVERAGE')
            if len({x['sample_id'] for x in samples}) != len(samples):
                fail('CAMPAIGN_REPORT_SAMPLE_COVERAGE')
        samples = fold['partitions']['test']['samples']
        predictions = fold['predictions']
        if fold['parameters'] is None:
            if predictions: fail('CAMPAIGN_REPORT_PREDICTION_COVERAGE')
        else:
            fields = ('sample_id', 'symbol', 'date', 'feature_time', 'feature_available_at', 'label', 'label_end', 'label_available_at')
            if [{k: p[k] for k in fields} for p in predictions] != [{k: p[k] for k in fields} for p in samples]:
                fail('CAMPAIGN_REPORT_PREDICTION_COVERAGE')


def _validate_reports(summary, reports):
    expected = {a['job_id']: (m, a) for m in summary['members'] for a in m['attempts'] if a['status'] == 'SUCCEEDED'}
    seen = set()
    for item in reports:
        report = item['report']; job_id = item['job_id']
        if job_id not in expected or job_id in seen: fail('CAMPAIGN_REPORT_BINDING')
        member, attempt = expected[job_id]
        content = report['content']
        kind = 'comparison_report' if member['family'] == 'COMPARISON' else 'wf_report'
        field = 'comparison_id' if member['family'] == 'COMPARISON' else 'plan_id'
        if (item['member_id'] != member['member_id'] or report['kind'] != kind
                or digest(content) != report['content_sha256'] or report['id'] != 'pf_' + kind + '_' + report['content_sha256'][:24]
                or content.get('run_id') != job_id or content.get(field) != attempt['token']['plan_id']
                or content.get('manifest_hash') != attempt['token']['manifest_sha256']
                or content.get('data_hash') != member['binding']['manifest']['content']['input_hashes']['dataset_content']
                or (member['family'] == 'WALKFORWARD' and content.get('phase') != 'DEVELOPMENT')):
            fail('CAMPAIGN_REPORT_INTEGRITY')
        _validate_report_structure(member['family'], member['binding']['manifest']['content'], content)
        seen.add(job_id)
    if seen != set(expected): fail('CAMPAIGN_REPORT_COVERAGE')


def verify_snapshot(snapshot, expected_sha256):
    _bounded(snapshot)
    if digest(snapshot) != expected_sha256 or snapshot.get('schema_version') != SCHEMA: fail('CAMPAIGN_BUNDLE_IDENTITY')
    protocol = snapshot['protocol']
    if digest({k: v for k, v in protocol.items() if k != 'sha256'}) != protocol['sha256']: fail('CAMPAIGN_PROTOCOL_INTEGRITY')
    summary = _derive(protocol, snapshot['events'])
    if summary != snapshot['summary']: fail('CAMPAIGN_SUMMARY_MISMATCH')
    _validate_reports(summary, snapshot['reports'])
    from .research_campaign_statistics import evaluate
    if evaluate(protocol, summary, snapshot['reports']) != snapshot['comparison']:
        fail('CAMPAIGN_COMPARISON_MISMATCH')
    return {'status': 'VERIFIED_HISTORICAL_ACCOUNTING', 'summary': summary,
            'source_sha256': expected_sha256, 'current_authority_restored': False, 'live_authorized': False,
            'original_experiment_reexecuted': False, 'decision': 'INCONCLUSIVE'}


@router.post('/research-campaigns/verify')
def verify(body: VerifyInput):
    _bounded(body.model_dump(mode='json'))
    snapshot = body.snapshot
    if body.canonical_snapshot_json is not None:
        try: snapshot = json.loads(body.canonical_snapshot_json)
        except (ValueError, TypeError): fail('CAMPAIGN_CANONICAL_JSON', status=422)
        if snapshot != body.snapshot: fail('CAMPAIGN_CANONICAL_MISMATCH')
    try: return verify_snapshot(snapshot, body.expected_sha256)
    except (KeyError, TypeError, ValueError) as exc:
        fail('CAMPAIGN_BUNDLE_INVALID', str(type(exc).__name__), 422)
