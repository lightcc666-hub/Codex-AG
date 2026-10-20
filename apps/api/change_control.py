"""Append-only P060 requests and evidence; governance remains the approval authority."""
from __future__ import annotations
import copy
import json
import time
from typing import Literal
from fastapi import APIRouter, HTTPException, Request, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from .core import database, digest, now, require_running
from .admission import coordinated_mutation
from .portfolio_research import read_object, store_object
from . import change_impact_core as core

router = APIRouter()
SCHEMA = 'change-control-history-v1'
LIMIT = 16 * 1024 * 1024
MAX_HISTORY = 1000
REQUEST_KIND = 'change_request'
EVENT_KIND = 'change_event'
EVIDENCE_KIND = 'change_evidence'


def fail(code, message='变更控制证据或当前来源不满足契约', status=409):
    raise HTTPException(status, {'code': code, 'message': message})


def bounded(value):
    if len(json.dumps(value, ensure_ascii=False, allow_nan=False).encode()) > LIMIT:
        fail('CHANGE_BYTE_LIMIT', '变更证据超过16MiB上限', 413)
    return value


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Candidate(Strict):
    family: Literal['RULE_BASELINE', 'MODEL', 'PORTFOLIO', 'COMPARISON', 'WALKFORWARD', 'PERIOD_REPORT']
    source_id: str = Field(min_length=1, max_length=180)


class PreviewInput(Strict):
    before_strategy_version_id: str = Field(min_length=1, max_length=180)
    candidate: Candidate | None = None
    display_patch: dict[str, str] | None = None
    report_fee_basis: Literal['AFTER_COST', 'BEFORE_FEES_DIAGNOSTIC'] | None = None
    reason: str = Field(min_length=3, max_length=1000)

    @model_validator(mode='after')
    def choice(self):
        if sum(value is not None for value in (self.candidate, self.display_patch, self.report_fee_basis)) != 1:
            raise ValueError('Exactly one supported change input is required')
        if self.display_patch is not None:
            if not self.display_patch or set(self.display_patch) - core.DISPLAY_FIELDS:
                raise ValueError('Only registered display fields are permitted')
            if any(not value.strip() or len(value) > 1000 for value in self.display_patch.values()):
                raise ValueError('Display text must be bounded and meaningful')
        return self


class RegisterInput(PreviewInput):
    expected_preview_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')


class RevalidateInput(Strict):
    expected_head_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    expected_plan_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')


class DecisionInput(Strict):
    expected_head_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    action: Literal['APPLY_DISPLAY', 'APPROVE_DEVELOPMENT', 'SUSPEND']
    reason: str = Field(min_length=3, max_length=1000)


class VerifyInput(Strict):
    snapshot: dict
    expected_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    canonical_snapshot_json: str | None = Field(default=None, max_length=LIMIT)


def _owner(request):
    if getattr(request.state, 'actor', None) != 'owner': fail('CHANGE_OWNER_REQUIRED', '变更登记与生效须由owner操作', 403)
    return request.state.actor


def _key(request):
    value = request.headers.get('Idempotency-Key', '')
    if not value or len(value) > 160: fail('IDEMPOTENCY_REQUIRED', '需要有界幂等键', 400)
    return value


def _objects(var, kind):
    with database(var) as connection:
        ids = [row[0] for row in connection.execute('SELECT id FROM portfolio_objects WHERE kind=? ORDER BY created_at,id LIMIT ?', (kind, MAX_HISTORY + 1))]
    if len(ids) > MAX_HISTORY: fail('CHANGE_HISTORY_LIMIT', '变更历史超出有界读取上限', 413)
    return [read_object(var, identifier, kind) for identifier in ids]


def _ref(value):
    return {key: value[key] for key in ('type', 'id', 'sha256')}


def _seal(value):
    value = copy.deepcopy(value); value.pop('sha256', None)
    return {**value, 'sha256': core.canonical_digest(value)}


def _replace_root(graph, old, new):
    graph = copy.deepcopy(graph)
    for node in graph['nodes']:
        if _ref(node) == old: node.update(new)
    for edge in graph['edges']:
        for key in ('source', 'target'):
            if edge[key] == old: edge[key] = copy.deepcopy(new)
        if edge['provenance']['source_ref'] == old: edge['provenance']['source_ref'] = copy.deepcopy(new)
    graph['roots'] = [new if item == old else item for item in graph['roots']]
    return graph


def _report_inputs(var, source):
    from . import research_report_governance as report_module
    from .walkforward_research import _report
    report = source['content']
    if source['family'] != 'PERIOD_REPORT': fail('CHANGE_REPORT_FAMILY', '计算口径修正仅支持已发表的研究期报告')
    frozen_source = report['source']
    if frozen_source['identity'] != report_module.identity(): fail('CHANGE_REPORT_ENGINE_CHANGED')
    development = _report(var, report['report_input']['plan_id'], 'DEVELOPMENT')
    if development['id'] != frozen_source['development_report_id'] or development['content_sha256'] != frozen_source['development_report_sha256']:
        fail('CHANGE_REPORT_DEVELOPMENT_CHANGED')
    plan = read_object(var, report['report_input']['plan_id'], 'wf_plan')
    if plan['content_sha256'] != frozen_source['plan_sha256']: fail('CHANGE_REPORT_PLAN_CHANGED')
    return {'arms': development['content']['portfolio']['arms'], 'policy': report['policy'],
            'report_input': report['report_input'], 'source': frozen_source,
            'flows': plan['content']['portfolio_protocol']['objects']['flows']['content']}


def _report_calculation(inputs, fee_basis):
    return {'schema': 'REPORT_FEE_BASIS_V1', 'fee_basis': fee_basis,
            'ledger_sha256': digest({'arms': inputs['arms'], 'flows': inputs['flows']}),
            'engine_sha256': digest(inputs['source']['identity']), 'report_input_sha256': digest(inputs['report_input']),
            'other_policy_sha256': digest({key: value for key, value in inputs['policy'].items() if key != 'fee_basis'})}


def preview_value(var, body):
    from .change_control_resolver import resolve_change_inputs
    body = PreviewInput.model_validate(body.model_dump(mode='json', exclude={'expected_preview_sha256'}) if isinstance(body, BaseModel) else body)
    resolved = resolve_change_inputs(var, body.before_strategy_version_id, body.candidate.model_dump(mode='json') if body.candidate else None)
    before, after, graph = copy.deepcopy(resolved['before']), copy.deepcopy(resolved['after']), copy.deepcopy(resolved['graph'])
    from .research_strategy_governance import source_eligibility
    eligibility = {side: source_eligibility(var, resolved['resolved_objects'][side]) for side in ('before', 'after')}
    if any(value['status'] != 'RESOLVED_LOCAL_INPUTS' for value in eligibility.values()):
        graph['coverage']['complete'] = False
    resolved.setdefault('scan_details', {})['current_source_eligibility'] = eligibility
    origin = _ref(before)
    if body.display_patch is not None:
        after['display'] = {**before.get('display', {}), **body.display_patch}
        after['id'] = 'display_revision_' + digest({'source': origin, 'patch': body.display_patch})[:24]
        after = _seal(after)
        journey = 'DISPLAY_REVISION'
    elif body.report_fee_basis is not None:
        inputs = _report_inputs(var, resolved['before_source'])
        if inputs['policy']['fee_basis'] == body.report_fee_basis: fail('CHANGE_NO_REPORT_DIFFERENCE', '报告口径没有变化')
        before['calculation'] = _report_calculation(inputs, inputs['policy']['fee_basis']); before = _seal(before)
        after = copy.deepcopy(before); after['calculation']['fee_basis'] = body.report_fee_basis
        after['id'] = 'report_revision_' + digest({'source': origin, 'fee_basis': body.report_fee_basis})[:24]; after = _seal(after)
        graph = _replace_root(graph, origin, _ref(before))
        journey = 'REPORT_FEE_BASIS'
    else:
        journey = 'DECISION_VERSION'
    try:
        classification = core.classify_change(before, after)
        impact = core.impact_closure(graph['nodes'], graph['edges'], graph['roots'], graph['coverage'])
        plan = core.build_revalidation_plan(classification, impact)
    except core.ImpactError as error: fail('CHANGE_CORE_REJECTED', '差异或影响图超出已登记契约：' + str(error), 422)
    value = {'schema_version': SCHEMA, 'journey': journey, 'classification': classification, 'impact': impact, 'plan': plan,
             'source_bindings': {'before': resolved['before_source'], 'after': resolved['after_source'],
                                 'before_strategy_version_id': body.before_strategy_version_id,
                                 'before_head_sha256': resolved['before_head_sha256']},
             'resolved_objects': resolved['resolved_objects'], 'scan_details': resolved.get('scan_details', {}),
             'scan_facts': resolved['scan_facts'],
             'scope': 'DEVELOPMENT_RESEARCH_ONLY', 'live_authorized': False, 'promotion_authorized': False}
    return bounded({**value, 'preview_sha256': digest(value)})


def _event_semantics(events, preview):
    """Structural lifecycle checks shared online/offline, without numerical execution."""
    state = 'REGISTERED'; attempt = None; evidence = None
    decisions = {'DISPLAY_APPLIED', 'DEVELOPMENT_APPROVED', 'REPORT_CORRECTION_APPLIED'}
    allowed = decisions | {'SUSPENDED', 'REVALIDATION_STARTED', 'REVALIDATION_FAILED', 'REVALIDATION_SUCCEEDED'}
    for event in events:
        content = event['content']; action = content['action']; data = content['data']
        if action not in allowed or content['actor'] != 'owner': raise ValueError('EVENT_ACTOR_ACTION')
        if content['live_authorized'] is not False or content['promotion_authorized'] is not False: raise ValueError('EVENT_AUTHORITY')
        if state == 'SUSPENDED': raise ValueError('EVENT_AFTER_SUSPENSION')
        if action == 'REVALIDATION_STARTED':
            if preview['journey'] == 'DISPLAY_REVISION' or data['plan_sha256'] != preview['plan']['sha256']: raise ValueError('ATTEMPT_PLAN')
            attempt = content['idempotency_key']; evidence = None
        elif action in ('REVALIDATION_FAILED', 'REVALIDATION_SUCCEEDED'):
            if attempt != content['idempotency_key']: raise ValueError('ATTEMPT_SEQUENCE')
            attempt = None
            evidence = data['evidence_id'] if action == 'REVALIDATION_SUCCEEDED' else None
        elif action in decisions:
            if preview['plan']['status'] == 'BLOCKED': raise ValueError('BLOCKED_DECISION')
            journey = {'DISPLAY_APPLIED': 'DISPLAY_REVISION', 'DEVELOPMENT_APPROVED': 'DECISION_VERSION', 'REPORT_CORRECTION_APPLIED': 'REPORT_FEE_BASIS'}[action]
            if preview['journey'] != journey: raise ValueError('DECISION_JOURNEY')
            if action == 'DISPLAY_APPLIED':
                if preview['classification']['categories'] != ['COSMETIC']: raise ValueError('DISPLAY_CLASSIFICATION')
            elif not evidence or data['evidence_id'] != evidence: raise ValueError('DECISION_EVIDENCE')
            state = action
        elif action == 'SUSPENDED':
            if state not in decisions: raise ValueError('SUSPENSION_STATE')
            state = action
    return state


def _history(var, identifier):
    request = read_object(var, identifier, REQUEST_KIND)
    events = [event for event in _objects(var, EVENT_KIND) if event['content']['change_id'] == identifier]
    events.sort(key=lambda value: value['content']['sequence'])
    previous = request['content_sha256']; state = 'REGISTERED'
    for index, event in enumerate(events, 1):
        content = event['content']
        if content['sequence'] != index or content['previous_sha256'] != previous or content['request_sha256'] != request['content_sha256']:
            fail('CHANGE_HISTORY_INTEGRITY')
        previous = event['content_sha256']
        if content['action'] in ('DISPLAY_APPLIED', 'DEVELOPMENT_APPROVED', 'SUSPENDED', 'REPORT_CORRECTION_APPLIED'):
            state = content['action']
    try:
        _event_semantics(events, request['content']['preview'])
    except (ValueError, KeyError, TypeError): fail('CHANGE_HISTORY_SEMANTICS')
    evidence_ids = [event['content']['data']['evidence_id'] for event in events if event['content']['action'] == 'REVALIDATION_SUCCEEDED']
    evidence = [read_object(var, item, EVIDENCE_KIND) for item in evidence_ids]
    return {'request': request, 'events': events, 'evidence': evidence, 'head_sha256': previous, 'status': state}


def _append(var, history, action, data, key, fingerprint):
    value = {'change_id': history['request']['id'], 'request_sha256': history['request']['content_sha256'],
             'sequence': len(history['events']) + 1, 'previous_sha256': history['head_sha256'],
             'action': action, 'data': data, 'idempotency_key': key, 'request_fingerprint': fingerprint,
             'created_at': now(), 'actor': 'owner', 'live_authorized': False, 'promotion_authorized': False}
    return store_object(var, EVENT_KIND, bounded(value))


def _replay(history, key, fingerprint):
    prior = [event for event in history['events'] if event['content']['idempotency_key'] == key]
    if prior:
        if any(event['content']['request_fingerprint'] != fingerprint for event in prior): fail('CHANGE_IDEMPOTENCY_CONFLICT')
        return {'status': prior[-1]['content']['action'], 'event': prior[-1], 'history': history, 'idempotent_replay': True}
    return None


def _current(var, history):
    stored = history['request']['content']
    current = preview_value(var, stored['request'])
    if current['preview_sha256'] != stored['preview']['preview_sha256']: fail('CHANGE_PREVIEW_STALE', '来源、依赖或治理head已变化；保留本次历史并重新预览登记')
    if current['plan']['status'] == 'BLOCKED': fail('CHANGE_PLAN_BLOCKED', '未知来源、未支持对象或不完整覆盖阻断当前生效')
    return current


def _require_head(history, expected):
    if history['head_sha256'] != expected: fail('CHANGE_HEAD_CHANGED', '请求历史head已变化，请刷新后重试')


def _success_evidence(history):
    attempts = [event for event in history['events'] if event['content']['action'].startswith('REVALIDATION_')]
    if not attempts or attempts[-1]['content']['action'] != 'REVALIDATION_SUCCEEDED':
        fail('CHANGE_EVIDENCE_REQUIRED', '最近一次重验尚未成功，不能以旧成功掩盖失败或未完成尝试')
    if not history['evidence']: fail('CHANGE_EVIDENCE_REQUIRED', '请先执行并完成当前计划的真实重验')
    evidence = history['evidence'][-1]
    content = evidence['content']; preview = history['request']['content']['preview']
    if content['plan_sha256'] != preview['plan']['sha256'] or content['preview_sha256'] != preview['preview_sha256'] or content['status'] != 'SUCCEEDED':
        fail('CHANGE_EVIDENCE_BINDING')
    verify_evidence(content, preview)
    return evidence


def _build_report_evidence(var, preview, body):
    from .research_report_governance import build_research_report
    inputs = _report_inputs(var, preview['source_bindings']['before'])
    before = build_research_report(inputs['arms'], inputs['policy'], inputs['report_input'], inputs['source'], inputs['flows'])
    expected = preview['source_bindings']['before']['content']
    if digest(before['content']) != digest(expected): fail('CHANGE_REPORT_REPLAY_DIFFERENT')
    policy = {**inputs['policy'], 'fee_basis': body.report_fee_basis}
    after = build_research_report(inputs['arms'], policy, inputs['report_input'], inputs['source'], inputs['flows'])
    return {'kind': 'REPORT_FEE_BASIS_V1', 'inputs': inputs, 'after_fee_basis': body.report_fee_basis,
            'before_report': before, 'after_report': after,
            'numeric_difference': {'before': before['content']['selected_return_view'], 'after': after['content']['selected_return_view']},
            'official_evaluation_fee_basis': 'AFTER_COST', 'old_report_preserved': True}


def verify_evidence(content, preview):
    """Recompute numerical evidence; content hashes alone never establish success."""
    if content['status'] != 'SUCCEEDED' or content['preview_sha256'] != preview['preview_sha256'] or content['plan_sha256'] != preview['plan']['sha256']:
        fail('CHANGE_EVIDENCE_BINDING')
    result = content['result']
    if preview['journey'] == 'REPORT_FEE_BASIS':
        from .research_report_governance import build_research_report, identity
        inputs = result['inputs']
        if result['kind'] != 'REPORT_FEE_BASIS_V1' or inputs['source']['identity'] != identity(): fail('CHANGE_REPORT_ENGINE_CHANGED')
        if _report_calculation(inputs, inputs['policy']['fee_basis']) != preview['classification']['before']['calculation']:
            fail('CHANGE_REPORT_INPUT_BINDING')
        if _report_calculation(inputs, result['after_fee_basis']) != preview['classification']['after']['calculation']:
            fail('CHANGE_REPORT_OUTPUT_BINDING')
        before = build_research_report(inputs['arms'], inputs['policy'], inputs['report_input'], inputs['source'], inputs['flows'])
        after = build_research_report(inputs['arms'], {**inputs['policy'], 'fee_basis': result['after_fee_basis']}, inputs['report_input'], inputs['source'], inputs['flows'])
        expected = {**result, 'before_report': before, 'after_report': after,
                    'numeric_difference': {'before': before['content']['selected_return_view'], 'after': after['content']['selected_return_view']}}
        if digest(expected) != digest(result) or digest(before['content']) != digest(preview['source_bindings']['before']['content']): fail('CHANGE_REPORT_REPLAY_DIFFERENT')
        if result.get('official_evaluation_fee_basis') != 'AFTER_COST' or result.get('old_report_preserved') is not True: fail('CHANGE_REPORT_AUTHORITY')
    elif preview['journey'] == 'DECISION_VERSION':
        from .unified_replay import verify
        envelope = result['envelope']; bundle = envelope['bundle']; source = preview['source_bindings']['after']
        if bundle['family'] != source['family'] or bundle['identifier'] != source['source_id'] or bundle['scope'] != 'DEVELOPMENT': fail('CHANGE_RESULT_SUBJECT')
        outcome = verify(envelope, envelope['bundle_sha256'])
        if outcome['status'] != 'EXACT' or digest(outcome) != digest(result['replay']): fail('CHANGE_REPLAY_DIFFERENT')
        if source['family'] in ('COMPARISON', 'PORTFOLIO', 'WALKFORWARD', 'PERIOD_REPORT'):
            if digest(bundle['governance_snapshot']['subject_object']['content']) != source['source_sha256']: fail('CHANGE_RESULT_SOURCE')
        elif source['family'] == 'MODEL':
            if digest(bundle['inputs']['config']) != digest(source['content']['config']): fail('CHANGE_RESULT_SOURCE')
        elif source['family'] == 'RULE_BASELINE':
            if digest(bundle['governance_snapshot']['subject_object']['facts']['manifest']) != source['source_sha256']: fail('CHANGE_RESULT_SOURCE')
        if source['family'] == 'COMPARISON':
            from .comparison_research import validate_complete_stress
            validate_complete_stress(bundle['expected'].get('execution_stress'))
        if result.get('source_sha256') != source['source_sha256']: fail('CHANGE_RESULT_SOURCE')
    else:
        fail('CHANGE_EVIDENCE_JOURNEY')
    return {'status': 'VERIFIED', 'plan_sha256': content['plan_sha256']}


@router.get('/change-controls/sources')
def sources(request: Request):
    from . import research_strategy_governance as governance
    versions, _ = governance._all(request.app.state.var_dir)
    return {'items': [{'version_id': value['id'], 'family': value['content']['manifest']['family'],
                       'source_id': value['content']['manifest']['source_id'], 'source_sha256': value['content']['manifest']['source_sha256']}
                      for value in versions], 'calculation_scope': 'REPORT_FEE_BASIS_V1_ONLY'}


@router.post('/change-controls/preview')
@coordinated_mutation
def preview(body: PreviewInput, request: Request):
    return preview_value(request.app.state.var_dir, body)


@router.post('/change-controls', status_code=201)
@coordinated_mutation
def register(body: RegisterInput, request: Request):
    actor = _owner(request); var = request.app.state.var_dir; require_running(var)
    key = _key(request); command = body.model_dump(mode='json')
    for previous in _objects(var, REQUEST_KIND):
        if previous['content']['idempotency_key'] == key:
            if previous['content']['registration_command'] != command: fail('CHANGE_IDEMPOTENCY_CONFLICT')
            return previous
    current = preview_value(var, body)
    if current['preview_sha256'] != body.expected_preview_sha256: fail('CHANGE_PREVIEW_STALE')
    return store_object(var, REQUEST_KIND, bounded({'request': body.model_dump(mode='json', exclude={'expected_preview_sha256'}),
                       'registration_command': command, 'preview': current, 'idempotency_key': key, 'actor': actor, 'created_at': now()}))


@router.get('/change-controls')
def list_requests(request: Request, limit: int = Query(100, ge=1, le=200)):
    return {'items': _objects(request.app.state.var_dir, REQUEST_KIND)[-limit:]}


@router.get('/change-controls/{identifier}')
def detail(identifier: str, request: Request):
    history = _history(request.app.state.var_dir, identifier)
    try:
        _current(request.app.state.var_dir, history)
        eligibility = {'status': 'CURRENT', 'live_authorized': False}
    except HTTPException as error:
        eligibility = {'status': 'BLOCKED', 'reason': error.detail.get('code', 'UNRESOLVED')}
    return {**history, 'current_eligibility': eligibility}


@router.post('/change-controls/{identifier}/revalidate')
@coordinated_mutation
def revalidate(identifier: str, body: RevalidateInput, request: Request):
    _owner(request); var = request.app.state.var_dir; require_running(var)
    history = _history(var, identifier); key = _key(request); fingerprint = digest(body.model_dump(mode='json'))
    previous = _replay(history, key, fingerprint)
    if previous: return previous
    _require_head(history, body.expected_head_sha256)
    if history['status'] == 'SUSPENDED': fail('CHANGE_SUSPENDED', '已暂停的变更不能追加重验，请重新登记后续变更')
    current = _current(var, history)
    if current['plan']['sha256'] != body.expected_plan_sha256: fail('CHANGE_PLAN_CHANGED')
    if current['journey'] == 'DISPLAY_REVISION': fail('CHANGE_DISPLAY_NO_REVALIDATION', '展示修订无需经济重验，请追加展示修订')
    _append(var, history, 'REVALIDATION_STARTED', {'plan_sha256': body.expected_plan_sha256, 'budget_seconds': 120, 'maximum_bundle_bytes': LIMIT}, key, fingerprint)
    started = time.monotonic()
    try:
        command = PreviewInput.model_validate(history['request']['content']['request'])
        if current['journey'] == 'REPORT_FEE_BASIS':
            result = _build_report_evidence(var, current, command)
        else:
            from .replay_exports import export
            from .unified_replay import verify
            source = current['source_bindings']['after']
            try:
                envelope = export(source['family'], source['source_id'], request, scope='DEVELOPMENT')
            except HTTPException as error:
                code = error.detail.get('code', '') if isinstance(error.detail, dict) else ''
                if code in ('COMPARISON_REPORT_NOT_READY', 'MODEL_NOT_AVAILABLE'):
                    fail('CHANGE_PUBLISHED_RESULT_REQUIRED', '请先通过原研究流程完成候选正式结果，再重新预览登记；本接口仅重建已有结果')
                raise
            replay = verify(envelope, envelope['bundle_sha256'])
            result = {'kind': 'DEVELOPMENT_RECONSTRUCTION', 'envelope': envelope, 'replay': replay, 'source_sha256': source['source_sha256']}
        content = {'change_id': identifier, 'preview_sha256': current['preview_sha256'], 'plan_sha256': current['plan']['sha256'],
                   'status': 'SUCCEEDED', 'result': result, 'elapsed_seconds': time.monotonic() - started, 'budget_seconds': 120,
                   'attempt_sequence': len(_history(var, identifier)['events']), 'live_authorized': False}
        if content['elapsed_seconds'] > 120: fail('CHANGE_EXECUTION_BUDGET', '本次重验超过120秒预算')
        bounded(content); verify_evidence(content, current)
        _current(var, history)
        content['elapsed_seconds'] = time.monotonic() - started
        if content['elapsed_seconds'] > 120: fail('CHANGE_EXECUTION_BUDGET', '本次重验超过120秒预算')
        evidence = store_object(var, EVIDENCE_KIND, content)
        _append(var, _history(var, identifier), 'REVALIDATION_SUCCEEDED', {'evidence_id': evidence['id'], 'evidence_sha256': evidence['content_sha256']}, key, fingerprint)
        return {'status': 'SUCCEEDED', 'evidence': evidence, 'history': _history(var, identifier)}
    except Exception as error:
        code = error.detail.get('code', 'CHANGE_EXECUTION_FAILED') if isinstance(error, HTTPException) and isinstance(error.detail, dict) else 'CHANGE_EXECUTION_FAILED'
        _append(var, _history(var, identifier), 'REVALIDATION_FAILED', {'code': code, 'elapsed_seconds': time.monotonic() - started, 'plan_sha256': body.expected_plan_sha256}, key, fingerprint)
        if isinstance(error, HTTPException): raise
        fail(code, '重验失败，尝试已保留；请查询历史后处理')


def _scope(history):
    preview = history['request']['content']['preview']
    return {'change_id': history['request']['id'], 'plan_sha256': preview['plan']['sha256'],
            'objects_actions': [{'object': _ref(preview['classification']['after']), 'action': 'DEVELOPMENT_RESEARCH_USE'}]}


def validate_registration_scope(var, manifest, binding):
    binding = binding.model_dump(mode='json') if isinstance(binding, BaseModel) else binding
    history = _history(var, binding['change_id']); current = _current(var, history)
    if digest(binding) != digest(_scope(history)) or current['journey'] != 'DECISION_VERSION': fail('CHANGE_SCOPE_BINDING')
    if history['status'] == 'SUSPENDED': fail('CHANGE_SUSPENDED')
    evidence = _success_evidence(history)
    source = current['source_bindings']['after']
    if any(manifest[key] != source[key] for key in ('family', 'source_id', 'source_sha256')) or manifest['parent_version_id'] != current['source_bindings']['before_strategy_version_id']:
        fail('CHANGE_VERSION_SCOPE')
    return {'status': 'VERIFIED_CHANGE_SCOPE', **binding, 'evidence_sha256': evidence['content_sha256'], 'live_authorized': False, 'promotion_authorized': False}


def validate_governance_scope(var, version_id, scope):
    from . import research_strategy_governance as governance
    manifest = read_object(var, version_id, governance.VERSION_KIND)['content']['manifest']
    return validate_registration_scope(var, manifest, scope)


def scoped_usage(var, version_id, scope):
    try:
        result = validate_governance_scope(var, version_id, scope)
        return {**result, 'status': 'APPROVED_CURRENT'}
    except (HTTPException, KeyError, ValueError, TypeError):
        return {'status': 'BLOCKED', 'reason': 'CHANGE_SCOPE_NOT_CURRENT', 'live_authorized': False}


@router.post('/change-controls/{identifier}/decisions')
@coordinated_mutation
def decide(identifier: str, body: DecisionInput, request: Request):
    actor = _owner(request); var = request.app.state.var_dir; require_running(var)
    history = _history(var, identifier); key = _key(request); fingerprint = digest(body.model_dump(mode='json'))
    previous = _replay(history, key, fingerprint)
    if previous: return previous
    _require_head(history, body.expected_head_sha256)
    if body.action == 'SUSPEND':
        if history['status'] not in ('DEVELOPMENT_APPROVED', 'DISPLAY_APPLIED', 'REPORT_CORRECTION_APPLIED'): fail('CHANGE_SUSPEND_STATE')
        prior = next((event for event in reversed(history['events']) if event['content']['action'] == 'DEVELOPMENT_APPROVED'), None)
        data = {'reason': body.reason}
        if prior:
            from . import research_strategy_governance as governance
            version_id = prior['content']['data']['strategy_version_id']; govern_history = governance.history_value(var, version_id)
            receipt = governance.append_event(var, version_id, governance.EventInput(action='SUSPENDED', expected_head_sha256=govern_history['head_sha256'], reason=body.reason, change_control_scope=_scope(history)), key + ':governance', actor)
            data.update(strategy_version_id=version_id, governance_event=receipt['event'], governance_history=governance.export_strategy_history(var, version_id))
        event = _append(var, history, 'SUSPENDED', data, key, fingerprint)
        return {'event': event, 'history': _history(var, identifier)}
    current = _current(var, history)
    if history['status'] == 'SUSPENDED': fail('CHANGE_SUSPENDED', '已暂停的变更保留历史；请重新登记后续变更')
    if body.action == 'APPLY_DISPLAY':
        if current['classification']['categories'] != ['COSMETIC'] or current['journey'] != 'DISPLAY_REVISION': fail('CHANGE_NOT_DISPLAY_ONLY')
        revision = store_object(var, 'change_display_revision', {'change_id': identifier,
            'subject': _ref(current['classification']['before']), 'revision': current['classification']['after'],
            'plan_sha256': current['plan']['sha256'], 'strategy_and_observation_unchanged': True})
        event = _append(var, history, 'DISPLAY_APPLIED', {'revision_id': revision['id'], 'revision_sha256': revision['content_sha256']}, key, fingerprint)
    else:
        evidence = _success_evidence(history)
        if current['journey'] == 'REPORT_FEE_BASIS':
            event = _append(var, history, 'REPORT_CORRECTION_APPLIED', {'evidence_id': evidence['id'], 'old_report_id': current['source_bindings']['before']['source_id'], 'reason': body.reason}, key, fingerprint)
        elif current['journey'] == 'DECISION_VERSION':
            from . import research_strategy_governance as governance
            source = current['source_bindings']['after']
            version = governance.register_version(var, governance.RegisterInput(family=source['family'], source_id=source['source_id'], parent_version_id=current['source_bindings']['before_strategy_version_id'], expected_source_sha256=source['source_sha256']), key + ':version', actor, resolution_version=3, change_control_binding=_scope(history))
            govern_history = governance.history_value(var, version['id'])
            if govern_history['historical_state'] == 'REGISTERED':
                governance.append_event(var, version['id'], governance.EventInput(action='REQUESTED', expected_head_sha256=govern_history['head_sha256'], reason=body.reason), key + ':requested', actor)
            govern_history = governance.history_value(var, version['id'])
            receipt = governance.append_event(var, version['id'], governance.EventInput(action='RESEARCH_USE_APPROVED', expected_head_sha256=govern_history['head_sha256'], reason=body.reason, change_control_scope=_scope(history)), key + ':approved', actor)
            event = _append(var, history, 'DEVELOPMENT_APPROVED', {'strategy_version_id': version['id'], 'governance_event': receipt['event'], 'scope': _scope(history), 'evidence_id': evidence['id'], 'governance_history': governance.export_strategy_history(var, version['id']), 'unapproved_followup_objects': [item for item in current['plan']['objects'] if item['object'] != _ref(current['classification']['after'])]}, key, fingerprint)
        else: fail('CHANGE_DECISION_JOURNEY')
    return {'event': event, 'history': _history(var, identifier), 'live_authorized': False}


@router.get('/change-controls/{identifier}/bundle')
def bundle(identifier: str, request: Request):
    history = _history(request.app.state.var_dir, identifier)
    snapshot = {'schema_version': SCHEMA, **history, 'current_authority_restored': False}
    bounded(snapshot)
    return {'snapshot': snapshot, 'expected_sha256': digest(snapshot),
            'canonical_snapshot_json': json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)}


def _verify_preview_sources(preview, command):
    from .change_control_resolver import normalized_components, verify_resolved_graph
    facts = verify_resolved_graph(preview['impact']['graph'], preview['scan_facts'])
    origin = preview['source_bindings']['before']
    expected_root = [{'type': origin['family'], 'id': origin['source_id'], 'source_sha256': origin['source_sha256']}]
    if digest(facts['root_source_bindings']) != digest(expected_root): raise ValueError('GRAPH_ROOT_SOURCE_BINDING')
    snapshots = {}
    for side in ('before', 'after'):
        source = preview['source_bindings'][side]
        manifest = preview['resolved_objects'][side]
        if digest(source['content']) != source['source_sha256'] or manifest['source'] != source:
            raise ValueError('SOURCE_MANIFEST_BINDING')
        components = normalized_components(source, manifest.get('resolved_plan'), manifest.get('resolved_rules'), manifest.get('resolved_model'))
        if digest(components) != digest(manifest['components']): raise ValueError('RESOLVED_COMPONENT_BINDING')
        snapshots[side] = _seal({'subject_id': command['before_strategy_version_id'], 'type': source['family'],
                                'id': source['source_id'], 'component_resolution_version': 3, 'components': components})
    before, after = snapshots['before'], snapshots['after']
    if preview['journey'] == 'DISPLAY_REVISION':
        patch = PreviewInput.model_validate(command).display_patch
        after['display'] = {**before.get('display', {}), **patch}
        after['id'] = 'display_revision_' + digest({'source': _ref(before), 'patch': patch})[:24]
        after = _seal(after)
    elif preview['journey'] == 'REPORT_FEE_BASIS':
        original = preview['source_bindings']['before']['content']
        old_ref = _ref(before)
        calculation = preview['classification']['before']['calculation']
        if calculation['engine_sha256'] != digest(original['source']['identity']) or calculation['report_input_sha256'] != digest(original['report_input']) or calculation['other_policy_sha256'] != digest({key: value for key, value in original['policy'].items() if key != 'fee_basis'}) or calculation['fee_basis'] != original['policy']['fee_basis']:
            raise ValueError('CALCULATION_SOURCE_BINDING')
        before['calculation'] = calculation; before = _seal(before)
        after = copy.deepcopy(before); after['calculation']['fee_basis'] = command['report_fee_basis']
        after['id'] = 'report_revision_' + digest({'source': old_ref, 'fee_basis': command['report_fee_basis']})[:24]
        after = _seal(after)
    elif preview['journey'] == 'DECISION_VERSION':
        candidate = command['candidate']
        if candidate != {'family': after['type'], 'source_id': after['id']}: raise ValueError('CANDIDATE_SOURCE_BINDING')
    else: raise ValueError('JOURNEY')
    expected = core.classify_change(before, after)
    if digest(expected) != digest(preview['classification']): raise ValueError('CLASSIFICATION_SOURCE_BINDING')


def verify_change_bundle(snapshot, expected_sha256, canonical_snapshot_json=None):
    """Historical reconstruction, never current authorization or external provenance."""
    base = {'status': 'REJECTED', 'current_authority_restored': False, 'live_authorized': False, 'promotion_authorized': False}
    try:
        bounded(snapshot)
        if canonical_snapshot_json is not None:
            import hashlib
            from .unified_replay import transport_equivalent
            restored = json.loads(canonical_snapshot_json)
            if hashlib.sha256(canonical_snapshot_json.encode()).hexdigest() != expected_sha256 or not transport_equivalent(restored, snapshot): raise ValueError('CANONICAL_BINDING')
            snapshot = restored
        if digest(snapshot) != expected_sha256 or snapshot['schema_version'] != SCHEMA or snapshot['current_authority_restored'] is not False: raise ValueError('BUNDLE_BINDING')
        def check_object(value, kind):
            if value['kind'] != kind or digest(value['content']) != value['content_sha256'] or value['id'] != 'pf_' + kind + '_' + value['content_sha256'][:24]: raise ValueError('OBJECT_BINDING')
        registered = snapshot['request']; check_object(registered, REQUEST_KIND)
        preview = registered['content']['preview']
        if digest({key: value for key, value in preview.items() if key != 'preview_sha256'}) != preview['preview_sha256']: raise ValueError('PREVIEW_BINDING')
        _verify_preview_sources(preview, registered['content']['request'])
        core.verify_plan(preview['plan'], preview['classification'], preview['impact'])
        # Actual source objects remain independently bound, not inferred from text IDs.
        for side in ('before', 'after'):
            source = preview['source_bindings'][side]
            if digest(source['content']) != source['source_sha256']: raise ValueError('SOURCE_BINDING')
        _event_semantics(snapshot['events'], preview)
        previous = registered['content_sha256']; state = 'REGISTERED'; evidence_ids = []
        evidence_map = {value['id']: value for value in snapshot['evidence']}
        approved_governance = None
        allowed_events = {'REVALIDATION_STARTED', 'REVALIDATION_FAILED', 'REVALIDATION_SUCCEEDED', 'DISPLAY_APPLIED', 'DEVELOPMENT_APPROVED', 'SUSPENDED', 'REPORT_CORRECTION_APPLIED'}
        for sequence, event in enumerate(snapshot['events'], 1):
            check_object(event, EVENT_KIND); content = event['content']
            if content['change_id'] != registered['id'] or content['sequence'] != sequence or content['previous_sha256'] != previous or content['request_sha256'] != registered['content_sha256']: raise ValueError('EVENT_CHAIN')
            if content['action'] not in allowed_events: raise ValueError('UNKNOWN_EVENT')
            if content['live_authorized'] is not False or content['promotion_authorized'] is not False: raise ValueError('AUTHORITY')
            if content['action'] == 'DISPLAY_APPLIED' and (preview['journey'] != 'DISPLAY_REVISION' or preview['classification']['categories'] != ['COSMETIC']): raise ValueError('DISPLAY_SCOPE')
            if content['action'] in ('DEVELOPMENT_APPROVED', 'REPORT_CORRECTION_APPLIED'):
                if preview['plan']['status'] == 'BLOCKED' or not evidence_ids or content['data']['evidence_id'] != evidence_ids[-1][0]: raise ValueError('DECISION_EVIDENCE')
            if content['action'] == 'DEVELOPMENT_APPROVED':
                from .research_strategy_governance import verify_strategy_history
                governed = content['data']['governance_history']
                if verify_strategy_history(governed['snapshot'], governed['sha256'])['status'] != 'VERIFIED': raise ValueError('GOVERNANCE_HISTORY')
                scope = {'change_id': registered['id'], 'plan_sha256': preview['plan']['sha256'], 'objects_actions': [{'object': _ref(preview['classification']['after']), 'action': 'DEVELOPMENT_RESEARCH_USE'}]}
                if content['data']['scope'] != scope or governed['snapshot']['historical_state'] != 'RESEARCH_USE_APPROVED': raise ValueError('DECISION_SCOPE')
                last = governed['snapshot']['events'][-1]
                receipt = content['data']['governance_event']
                check_object(receipt, 'research_strategy_event')
                # Readback adds storage created_at; immutable event identity is its content/id/hash.
                if digest({key: value for key, value in last.items() if key != 'created_at'}) != digest({key: value for key, value in receipt.items() if key != 'created_at'}) or last['content']['request'].get('change_control_scope') != scope: raise ValueError('DECISION_GOVERNANCE_BINDING')
                if content['data']['strategy_version_id'] != governed['snapshot']['version']['id']: raise ValueError('DECISION_VERSION_BINDING')
                approved_governance = governed['snapshot']
            if content['action'] == 'SUSPENDED':
                data = content['data']
                if approved_governance is None:
                    if any(key in data for key in ('strategy_version_id', 'governance_event', 'governance_history')): raise ValueError('UNEXPECTED_SUSPENSION_AUTHORITY')
                else:
                    from .research_strategy_governance import verify_strategy_history
                    governed = data['governance_history']
                    if verify_strategy_history(governed['snapshot'], governed['sha256'])['status'] != 'VERIFIED': raise ValueError('SUSPENSION_HISTORY')
                    paused = governed['snapshot']
                    if paused['historical_state'] != 'SUSPENDED' or data['strategy_version_id'] != approved_governance['version']['id'] or digest(paused['version']) != digest(approved_governance['version']): raise ValueError('SUSPENSION_VERSION')
                    count = len(approved_governance['events'])
                    if len(paused['events']) <= count or digest(paused['events'][:count]) != digest(approved_governance['events']): raise ValueError('SUSPENSION_PRIOR_APPROVAL')
                    last = paused['events'][-1]; receipt = data['governance_event']
                    check_object(receipt, 'research_strategy_event')
                    scope = {'change_id': registered['id'], 'plan_sha256': preview['plan']['sha256'], 'objects_actions': [{'object': _ref(preview['classification']['after']), 'action': 'DEVELOPMENT_RESEARCH_USE'}]}
                    if last['content']['request']['action'] != 'SUSPENDED' or digest(last['content']['request'].get('change_control_scope')) != digest(scope): raise ValueError('SUSPENSION_SCOPE')
                    if digest({key: value for key, value in last.items() if key != 'created_at'}) != digest({key: value for key, value in receipt.items() if key != 'created_at'}): raise ValueError('SUSPENSION_RECEIPT')
            if content['action'] in ('DISPLAY_APPLIED', 'DEVELOPMENT_APPROVED', 'SUSPENDED', 'REPORT_CORRECTION_APPLIED'): state = content['action']
            if content['action'] == 'REVALIDATION_SUCCEEDED': evidence_ids.append((content['data']['evidence_id'], content['data']['evidence_sha256']))
            previous = event['content_sha256']
        if previous != snapshot['head_sha256'] or state != snapshot['status']: raise ValueError('HEAD_BINDING')
        if [(value['id'], value['content_sha256']) for value in snapshot['evidence']] != evidence_ids: raise ValueError('EVIDENCE_INVENTORY')
        for evidence in snapshot['evidence']:
            check_object(evidence, EVIDENCE_KIND)
            if evidence['content']['change_id'] != registered['id']: raise ValueError('EVIDENCE_CHANGE')
            verify_evidence(evidence['content'], preview)
        return {**base, 'status': 'VERIFIED', 'checks': ['SOURCE_CONTENT_BINDING', 'ACTUAL_DIFFERENCES', 'TYPED_IMPACT_CLOSURE', 'REVALIDATION_PLAN', 'EVENT_CHAIN', 'NUMERICAL_EVIDENCE_RECOMPUTED' if snapshot['evidence'] else 'NO_NUMERICAL_EXECUTION_CLAIMED'],
                'external_anchor_matched': True, 'limitations': ['TRUSTED_EXTERNAL_ANCHOR_REQUIRED', 'CURRENT_ELIGIBILITY_NOT_RESTORED', 'NO_REAL_FORWARD_QUALIFICATION']}
    except (HTTPException, ValueError, KeyError, TypeError, AttributeError, RecursionError, OverflowError):
        return {**base, 'reason': 'CHANGE_BUNDLE_INVALID'}


@router.post('/change-controls/verify')
def verify(body: VerifyInput):
    return verify_change_bundle(body.snapshot, body.expected_sha256, body.canonical_snapshot_json)
