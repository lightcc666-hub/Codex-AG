"""Immutable, content-addressed RAW feature versions using research publication storage."""
from __future__ import annotations
from datetime import datetime
from fastapi import APIRouter, Request, Query
from pydantic import BaseModel, ConfigDict, Field
from .core import database, digest
from .admission import coordinated_mutation
from . import portfolio_research as objects
from . import feature_expressions as expressions

router = APIRouter()
MAX_FEATURES = 8
PREPROCESSING = 'TRAIN_ONLY_STANDARDIZE_V1'


class FeatureInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=80)
    hypothesis: str = Field(min_length=1, max_length=1000)
    expression: str = Field(min_length=1, max_length=expressions.MAX_EXPRESSION)


class FeaturePublish(FeatureInput):
    preview_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')


class SetInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    feature_version_ids: list[str] = Field(min_length=1, max_length=MAX_FEATURES)


class SetPublish(SetInput):
    preview_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')


class WithdrawInput(BaseModel):
    model_config = ConfigDict(extra='forbid')


def _canonical(tree):
    op = tree['op']
    if op == 'field': return tree['name']
    if op == 'constant': return repr(tree['value'])
    if op in ('lag', 'rolling_mean', 'rolling_std'): return f"{op}({_canonical(tree['arg'])}, {tree['window']})"
    if op in ('neg', 'pos'): return f"({'-' if op == 'neg' else '+'}{_canonical(tree['arg'])})"
    return f"({_canonical(tree['left'])} {dict(add='+', sub='-', mul='*', div='/')[op]} {_canonical(tree['right'])})"


def definition_content(body):
    original = expressions.analyze_expression(body.expression)
    canonical = _canonical(original['tree'])
    return {'name': body.name, 'hypothesis': body.hypothesis, 'expression': canonical,
            'analysis': expressions.analyze_expression(canonical), 'research_view': 'RAW',
            'implementation_identity': expressions.implementation_identity()}


def _identifier(kind, content):
    return 'pf_' + kind + '_' + digest(content)[:24]


def _withdrawal_content(identifier):
    return {'version_id': identifier, 'state': 'WITHDRAWN'}


def _withdrawn(var, identifier):
    event_id = _identifier('feature_withdrawal', _withdrawal_content(identifier))
    with database(var) as connection:
        row = connection.execute('SELECT id FROM portfolio_objects WHERE id=?', (event_id,)).fetchone()
    if row:
        # Do not trust an unchecked metadata row as an immutable event.
        objects.read_object(var, event_id, 'feature_withdrawal')
    return row is not None


def _read(var, identifier, kind, require_active=False):
    value = objects.read_object(var, identifier, kind)
    _eligibility(var, value)
    if require_active and not value['eligible']:
        objects.fail('FEATURE_WITHDRAWN', '此版本已撤回，仅供历史审计，不允许新消费')
    return value


def _eligibility(var, value):
    value['status'] = 'WITHDRAWN' if _withdrawn(var, value['id']) else 'ACTIVE'
    reason = 'VERSION_WITHDRAWN' if value['status'] == 'WITHDRAWN' else None
    content = value['content']
    if reason is None and value['kind'] == 'feature_set':
        if any(_withdrawn(var, definition['version_id']) for definition in content['definitions']):
            reason = 'DEFINITION_WITHDRAWN'
    if reason is None and content.get('implementation_identity') != expressions.implementation_identity():
        reason = 'IMPLEMENTATION_CHANGED'
    value['eligible'] = reason is None
    value['eligibility_reason'] = reason
    return value


def _definition_snapshot(value):
    return {'version_id': value['id'], **value['content']}


def _build_set(definitions):
    if not 1 <= len(definitions) <= MAX_FEATURES: expressions.fail('FEATURE_COUNT', '因子集需要1至8个有序列')
    names = [item['name'] for item in definitions]
    ids = [item['version_id'] for item in definitions]
    if len(set(names)) != len(names) or len(set(ids)) != len(ids):
        expressions.fail('FEATURE_DUPLICATE', '因子集列名及定义版本不得重复')
    schema = [{'name': item['name'], 'version_id': item['version_id'], 'unit': item['analysis']['output_unit'],
               'role': 'FEATURE', 'type': 'finite_float64'} for item in definitions]
    return {'definitions': definitions, 'columns': names, 'schema': schema, 'schema_hash': digest(schema),
            'lookback': max(item['analysis']['lookback'] for item in definitions),
            'estimated_operations_per_row': sum(item['analysis']['estimated_operations'] for item in definitions),
            'implementation_identity': expressions.implementation_identity(), 'research_view': 'RAW',
            'preprocessing': PREPROCESSING, 'missing_policy': 'STRICT_FIXED_SESSION_WINDOW'}


def _set_content(var, body):
    content = _build_set([_definition_snapshot(_read(var, identifier, 'feature_definition', True))
                          for identifier in body.feature_version_ids])
    validate_snapshot({'version_id': _identifier('feature_set', content), **content})
    return content


def validate_snapshot(snapshot):
    """Rebuild executable definitions and ordered schema; rehashing tampering is insufficient."""
    if not isinstance(snapshot, dict): expressions.fail('FEATURE_SNAPSHOT_INVALID', '因子集快照格式无效')
    definitions = snapshot.get('definitions')
    if not isinstance(definitions, list) or not 1 <= len(definitions) <= MAX_FEATURES:
        expressions.fail('FEATURE_SNAPSHOT_INVALID', '因子集定义数量无效')
    verified = []
    for definition in definitions:
        try:
            body = FeatureInput.model_validate({key: definition[key] for key in ('name', 'hypothesis', 'expression')})
            expected = definition_content(body)
            expected = {'version_id': _identifier('feature_definition', expected), **expected}
        except (KeyError, TypeError, ValueError): expressions.fail('FEATURE_SNAPSHOT_INVALID', '因子定义快照格式无效')
        if definition != expected: expressions.fail('FEATURE_SNAPSHOT_CHANGED', '因子定义、单位、血缘或实现身份不符')
        verified.append(expected)
    content = _build_set(verified)
    expected = {'version_id': _identifier('feature_set', content), **content}
    if snapshot != expected: expressions.fail('FEATURE_SCHEMA_CHANGED', '有序列、研究视图、预处理或因子集版本不符')
    return snapshot


verify_snapshot = validate_snapshot


def resolve_feature_set(var, identifier, require_active=True):
    value = _read(var, identifier, 'feature_set', require_active)
    content = value['content']
    if require_active:
        for definition in content['definitions']:
            _read(var, definition['version_id'], 'feature_definition', True)
    return validate_snapshot({'version_id': value['id'], **content})


def load_snapshot(var_dir, identifier, allow_withdrawn=False):
    return resolve_feature_set(var_dir, identifier, require_active=not allow_withdrawn)


def check_budget(snapshot, row_count):
    if type(row_count) is not int or not 0 <= row_count <= expressions.MAX_ROWS:
        expressions.fail('FEATURE_ROWS_BUDGET', '因子输入行数超过20000上限')
    if row_count * snapshot['estimated_operations_per_row'] > expressions.MAX_OPERATIONS:
        expressions.fail('FEATURE_COST_BUDGET', '因子累计执行成本超过20000000上限')


def evaluate_feature_set(content, window_rows, decision_time, check=None, deadline=None):
    # Call validate_snapshot once at the trusted MODEL/preview boundary, not per sample.
    values, available, missing, dependencies = [], [], None, []
    for definition in content['definitions']:
        result = expressions.evaluate_expression(definition['analysis'], window_rows, decision_time, check, deadline)
        values.append(result['value'])
        missing = missing or result['missing_reason']
        if result['available_at']: available.append(result['available_at'])
        dependencies.append({'feature_version_id': definition['version_id'], 'indices': result['dependencies'],
                             'required_fields': definition['analysis']['required_fields']})
    return {'x': values, 'missing_reason': missing,
            'feature_available_at': max(available, key=datetime.fromisoformat) if available else None,
            'dependencies': dependencies}


def _cas(expected, content):
    if expected != digest(content): objects.fail('FEATURE_PREVIEW_CHANGED', '预览与发布输入不一致，请重新预览')


@router.get('/research/features/operators')
def operators(): return expressions.registry()


@router.post('/research/features/preview')
def preview_feature(body: FeatureInput):
    content = definition_content(body)
    return {'preview_sha256': digest(content), 'content': content}


@router.post('/research/features', status_code=201)
@coordinated_mutation
def publish_feature(body: FeaturePublish, request: Request):
    content = definition_content(body)
    _cas(body.preview_sha256, content)
    var = request.app.state.var_dir
    identifier = _identifier('feature_definition', content)
    if _withdrawn(var, identifier): objects.fail('FEATURE_WITHDRAWN', '相同定义已撤回；修改定义产生新版本后发布')
    return objects.store_object(var, 'feature_definition', content)


@router.post('/research/feature-sets/preview')
def preview_set(body: SetInput, request: Request):
    content = _set_content(request.app.state.var_dir, body)
    return {'preview_sha256': digest(content), 'content': content}


@router.post('/research/feature-sets', status_code=201)
@coordinated_mutation
def publish_set(body: SetPublish, request: Request):
    var = request.app.state.var_dir
    # Cross-process admission orders withdrawal and new consumption; this local
    # transaction also binds dependency eligibility to the immutable publication.
    with database(var):
        content = _set_content(var, body)
        _cas(body.preview_sha256, content)
        identifier = _identifier('feature_set', content)
        if _withdrawn(var, identifier): objects.fail('FEATURE_WITHDRAWN', '相同因子集已撤回；修改定义或顺序后发布新版本')
        return objects.store_object(var, 'feature_set', content)


def _list(var, kind, limit):
    values = objects._list(var, kind, limit)
    for value in values['items']:
        _eligibility(var, value)
    return values


@router.get('/research/features')
def list_features(request: Request, limit: int = Query(100, ge=1, le=200)):
    return _list(request.app.state.var_dir, 'feature_definition', limit)


@router.get('/research/feature-sets')
def list_sets(request: Request, limit: int = Query(100, ge=1, le=200)):
    return _list(request.app.state.var_dir, 'feature_set', limit)


@router.get('/research/features/{identifier}')
def get_feature(identifier: str, request: Request):
    return _read(request.app.state.var_dir, identifier, 'feature_definition')


@router.get('/research/feature-sets/{identifier}')
def get_set(identifier: str, request: Request):
    return _read(request.app.state.var_dir, identifier, 'feature_set')


def _withdraw(var, identifier, kind):
    with database(var):
        value = objects.read_object(var, identifier, kind)
        event = objects.store_object(var, 'feature_withdrawal', _withdrawal_content(identifier))
    return {'id': identifier, 'status': 'WITHDRAWN', 'event_id': event['id'], 'content_sha256': value['content_sha256']}


@router.post('/research/features/{identifier}/withdraw')
@coordinated_mutation
def withdraw_feature(identifier: str, body: WithdrawInput, request: Request):
    return _withdraw(request.app.state.var_dir, identifier, 'feature_definition')


@router.post('/research/feature-sets/{identifier}/withdraw')
@coordinated_mutation
def withdraw_set(identifier: str, body: WithdrawInput, request: Request):
    return _withdraw(request.app.state.var_dir, identifier, 'feature_set')
