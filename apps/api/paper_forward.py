"""Persisted preparation for two-symbol local paper trading, not permission to run.

Real source documents may be bound for review. Only explicitly synthetic retained
materials can exercise the existing portfolio kernel. No broker adapter, account
table, scheduler or effective-forward-day writer is introduced here.
"""
from datetime import date, datetime, timezone
import json
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .admission import coordinated_mutation
from .core import database, digest, require_running
from . import data, data_continuity as paging
from .portfolio_engine import PortfolioPolicy, AccountSnapshot, build_target, simulate_target, cents, money
from .portfolio_research import read_object
from .reference_data import get_reference

router = APIRouter()
MAX_RECORD_BYTES = 256 * 1024
MAX_TOTAL_BYTES = 4 * 1024 * 1024
MAX_RECORDS = 128
BOUNDARIES = {'real_runtime_enabled': False, 'effective_forward_days': 0,
              'live_enabled': False, 'broker_calls': 0, 'execution_account_created': False}
SCHEMA = {
    'paper_forward_preparations': '''CREATE TABLE IF NOT EXISTS paper_forward_preparations(
          id TEXT PRIMARY KEY, kind TEXT NOT NULL, parent_id TEXT,
          created_at TEXT NOT NULL, sha256 TEXT NOT NULL, content TEXT NOT NULL)''',
    'paper_preparation_no_update': '''CREATE TRIGGER IF NOT EXISTS paper_preparation_no_update
          BEFORE UPDATE ON paper_forward_preparations BEGIN SELECT RAISE(ABORT,'paper preparation immutable'); END''',
    'paper_preparation_no_delete': '''CREATE TRIGGER IF NOT EXISTS paper_preparation_no_delete
          BEFORE DELETE ON paper_forward_preparations BEGIN SELECT RAISE(ABORT,'paper preparation immutable'); END'''}


def clock():
    return datetime.now(timezone.utc).isoformat()


def fail(code, message, status=409):
    raise HTTPException(status, {'code': code, 'message': message})


def owner(request):
    if request.state.actor != 'owner':
        fail('PAPER_OWNER_REQUIRED', '准备单写入仅限本地所有者', 403)
    require_running(request.app.state.var_dir)


def init_db(var):
    with database(var) as c:
        existing = c.execute("SELECT 1 FROM sqlite_master WHERE name='paper_forward_preparations'").fetchone()
        if not existing:
            for statement in SCHEMA.values():
                c.execute(statement)
        prepared_store(c)  # Never silently repair an existing damaged table.


def prepared_store(c):
    if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='paper_forward_preparations'").fetchone():
        fail('PAPER_SCHEMA_NOT_PREPARED', '当前发行运行库尚未准备此功能的表；不自动迁移旧库', 503)
    normalize = lambda text: ' '.join(text.lower().split()).replace(' if not exists', '')
    for name, expected in SCHEMA.items():
        row = c.execute('SELECT sql FROM sqlite_master WHERE name=?', (name,)).fetchone()
        if row is None or not row[0] or normalize(row[0]) != normalize(expected):
            fail('PAPER_SCHEMA_INVALID', '准备记录表或不可变触发器不符，保持阻断')


def read(c, identifier, kind=None):
    prepared_store(c)
    row = c.execute('SELECT * FROM paper_forward_preparations WHERE id=?', (identifier,)).fetchone()
    if row is None or kind is not None and row['kind'] != kind:
        fail('PAPER_PREPARATION_NOT_FOUND', '准备记录不存在', 404)
    try:
        content = json.loads(row['content'])
    except (ValueError, TypeError):
        fail('PAPER_PREPARATION_INTEGRITY', '准备记录不可解析')
    if not isinstance(content, dict):
        fail('PAPER_PREPARATION_INTEGRITY', '准备记录类型不符')
    if (digest(content) != row['sha256'] or
            identifier != 'pp_' + row['kind'].lower() + '_' + row['sha256'][:24] or
            content.get('plan_id') != row['parent_id']):
        fail('PAPER_PREPARATION_INTEGRITY', '准备记录完整性不符')
    return {**dict(row), 'content': content}


def store(c, kind, content):
    prepared_store(c)
    encoded = json.dumps(content, ensure_ascii=True, allow_nan=False, sort_keys=True)
    sha = digest(content); identifier = 'pp_' + kind.lower() + '_' + sha[:24]
    if c.execute('SELECT 1 FROM paper_forward_preparations WHERE id=?', (identifier,)).fetchone():
        return {**read(c, identifier, kind), 'duplicate': True}
    count, size = storage_usage(c)
    if len(encoded) > MAX_RECORD_BYTES or count >= MAX_RECORDS or size + len(encoded) > MAX_TOTAL_BYTES:
        fail('PAPER_PREPARATION_CAPACITY', '准备记录达到有界容量；未写入，不删除历史记录')
    c.execute('INSERT INTO paper_forward_preparations VALUES(?,?,?,?,?,?)',
              (identifier, kind, content.get('plan_id'), clock(), sha, encoded))
    return {**read(c, identifier, kind), 'duplicate': False}


def storage_usage(c):
    """One unchanged content budget shared with purpose-closed virtual records."""
    count = size = 0
    for table in ('paper_forward_preparations', 'paper_virtual_records'):
        if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
            n, b = c.execute(f'SELECT COUNT(*),COALESCE(SUM(length(content)),0) FROM {table}').fetchone()
            count += n; size += b
    return count, size


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


class PlanInput(Strict):
    name: str = Field(min_length=1, max_length=100)
    source_version_id: str = Field(pattern=r'^srcv_[a-f0-9]{24}$')
    warmup_dataset_id: str = Field(min_length=1, max_length=100)
    rules_id: str = Field(pattern=r'^pf_rules_[a-f0-9]{24}$')
    symbols: list[str] = Field(min_length=2, max_length=2)
    initial_cash: str
    planned_start_date: date
    strategy: Literal['FIXED_EQUAL_WEIGHT_V1'] = 'FIXED_EQUAL_WEIGHT_V1'
    signal_time: Literal['18:00'] = '18:00'
    execution: Literal['NEXT_SESSION_DAILY_CLOSE_ESTIMATE'] = 'NEXT_SESSION_DAILY_CLOSE_ESTIMATE'
    cash_buffer: str
    max_participation: str
    slippage_bps: str

    @field_validator('symbols')
    @classmethod
    def universe(cls, values):
        import re
        if (len(set(values)) != 2 or {x[:2] for x in values} != {'SH', 'SZ'} or
                any(not re.fullmatch(r'(?:SH\.(?:600|601|603|605)|SZ\.(?:000|001|002|003))[0-9]{3}', x) for x in values)):
            raise ValueError('首用仅允许沪深主板各一只证券')
        return sorted(values)

    @field_validator('initial_cash')
    @classmethod
    def cash(cls, value):
        amount = cents(value)
        if not 0 < amount <= 100_000_000:
            raise ValueError('首用虚拟资金须为正且不超过100万元')
        return money(amount)


def policy(spec, end):
    try:
        return PortfolioPolicy.model_validate({
            'id': 'paper-fixed-equal-weight', 'version': 1, 'strategy_version': digest(spec),
            'top_n': 2, 'allowed_symbols': spec['symbols'], 'max_weight': '1',
            'cash_buffer': spec['cash_buffer'], 'max_participation': spec['max_participation'],
            'slippage_bps': spec['slippage_bps'], 'valid_until': end + 'T23:59:00+08:00',
            'session_close_time': '15:00', 'data_cutoff_time': spec['signal_time'],
            'fill_model': spec['execution']}).model_dump(mode='json')
    except ValidationError:
        fail('PAPER_POLICY_INVALID', '现金缓冲、成交参与率和滑点须为现有组合规则允许范围内的有限数字', 422)


def resolve(var, spec):
    """Read actual retained records. A caller cannot supply verified flags."""
    source, state = paging.source_state(var, spec['source_version_id'])
    if state['state'] != 'ACTIVE' or state['expired']:
        fail('PAPER_SOURCE_UNAVAILABLE', '来源已撤回或到期，准备及演练均阻断')
    meta = data.get_dataset_manifest(var, spec['warmup_dataset_id'])
    if meta.get('contains_revisions') or meta['row_count'] > 512:
        fail('PAPER_WARMUP_SCOPE', '首阶段仅接受最多512行、无修订的独立历史暖机快照')
    lineage = meta.get('paged_ingestion_lineage') or {}
    if (lineage.get('source_version_id') != source['id'] or
            lineage.get('source_sha256') != digest(source) or lineage.get('parent_dataset_id') is not None):
        fail('PAPER_WARMUP_SOURCE_BINDING', '历史快照须绑定同一来源的首次分页接收，不能凭同名来源关联')
    run = paging.get_run(var, lineage['run_id'])
    paging.eligible(var, run)
    ref = get_reference(var, source['spec']['reference_version_id'])
    rules = read_object(var, spec['rules_id'], 'rules')
    if (meta.get('reference_version_id') != ref['id'] or
            source['spec']['reference_sha256'] != ref['content_sha256'] or
            any(type(x) is not bool or x != source['spec']['synthetic'] for x in (meta['synthetic'], ref['synthetic']))):
        fail('PAPER_MATERIAL_BINDING', '参考版本或合成/真实材料标记不一致')
    rows = data.load_rows(var, meta['id'], include_revisions=True)
    if not rows or {r['symbol'] for r in rows} != set(spec['symbols']):
        fail('PAPER_UNIVERSE_MISMATCH', '快照须完整对应冻结的两只证券')
    if (meta['end_date'] >= spec['planned_start_date'] or
            any(data.aware(r['available_at']) > data.aware(clock()) for r in rows)):
        fail('PAPER_WARMUP_TIME', '暖机必须早于计划起点，未来可用记录不可用于当前准备')
    if any(r.get('company_action') != 'NONE' or r.get('price_type') != 'raw' for r in rows):
        fail('PAPER_ACTION_OR_ADJUSTMENT_UNSUPPORTED', '首阶段不支持公司行为或复权输入，未知状态也拒绝')
    receipts = paging.collect_receipts(var, run)
    if not receipts:
        fail('PAPER_RECEIPT_MISSING', '缺少系统接收回执')
    bindings = {'source_sha256': digest(source), 'source_event_id': state['event_id'],
        'reference_version_id': ref['id'], 'reference_sha256': ref['content_sha256'],
        'dataset_sha256': meta['content_sha256'], 'rows_sha256': digest(rows),
        'rules_sha256': rules['content_sha256'], 'receipts_sha256': digest(receipts),
        'engine_code_sha256': engine_identity()}
    return {'source': source, 'state': state, 'meta': meta, 'reference': ref,
            'rules': rules['content'], 'rules_received_at': rules['created_at'],
            'rows': rows, 'receipts': receipts, 'bindings': bindings}


def engine_identity():
    return digest({name: digest(Path(__file__).with_name(name).read_bytes()) for name in (
        'paper_forward.py', 'paper_daily.py', 'portfolio_engine.py', 'portfolio_actions.py', 'portfolio_evaluation.py',
        'data.py', 'raw_inputs.py', 'raw_normalization.py', 'reference_data.py', 'data_continuity.py', 'core.py')})


def assessment(spec, materials, plan_id=None):
    receipts = materials['receipts']; ref = materials['reference']; source = materials['source']
    issues = [
        {'code': 'MARKET_PERMISSION_UNVERIFIED', 'action': '补充当前行情接口、读取权限、允许缓存和研究用途的正式依据；不要求券商执行账户'},
        {'code': 'LICENSE_REVIEW_NOT_CONNECTED', 'action': '许可材料目前仅登记，尚无可信审核结论到运行准入的接线'},
        {'code': 'REFERENCE_AND_RULE_AUTHORITY_UNVERIFIED', 'action': '核验真实日历、证券状态、交易规则及费用来源；非空声明不构成认证'},
        {'code': 'FORWARD_ACTION_COVERAGE_UNVERIFIED', 'action': '需要运行区间公司行为监测；历史NONE标记不能证明未来无公司行为'},
        {'code': 'REAL_PAPER_RUNTIME_NOT_ENABLED', 'action': '独立真实日接收、计算、账本发表和报告尚未贯通；现有合成守卫保持'}]
    if source['spec']['synthetic']:
        issues.append({'code': 'TEST_MATERIALS_NOT_FORWARD', 'action': '测试材料只用于算法演练，不能取得真实观察资格'})
    day = spec['planned_start_date']
    if {d['exchange'] for d in ref['calendar'] if d['date'] == day and d['is_open']} != {'SH', 'SZ'}:
        issues.append({'code': 'PLANNED_SESSION_NOT_COVERED', 'action': '补充所选开始日的沪深开市日历；不猜测工作日'})
    return {'plan_id': plan_id, 'checked_at': clock(), 'status': 'BLOCKED',
        'issues': issues, 'bindings': materials['bindings'],
        'model_contract': {'kind': 'FIXED_RULE_NO_TRAINING', 'strategy': spec['strategy'],
                           'trained_model_required': False, 'strategy_effectiveness_verified': False},
        'warmup': {'dataset_id': spec['warmup_dataset_id'], 'first_received_at': min(r['received_at'] for r in receipts),
                   'last_received_at': max(r['received_at'] for r in receipts),
                   'provider_first_available_at_verified': False, 'forward_day_credit': 0,
                   'use': 'HISTORICAL_WARMUP_NOT_FORWARD_OBSERVATION'},
        'execution_scope': 'LOCAL_VIRTUAL_CASH_ONLY', 'broker_execution_account_required': False,
        'material_kind': 'SELF_AUTHORED_TEST_MATERIALS' if source['spec']['synthetic'] else 'USER_MATERIALS_UNVERIFIED',
        **BOUNDARIES}


def bound_materials(var, plan):
    content = plan['content']; materials = resolve(var, content['spec'])
    if materials['bindings'] != content['bindings']:
        fail('PAPER_PREPARATION_STALE', '来源治理或材料版本变化；旧准备单不能自动恢复，请明确登记新版本')
    return materials


@router.post('/paper-forward-plans', status_code=201)
@coordinated_mutation
def create_plan(body: PlanInput, request: Request):
    owner(request); var = request.app.state.var_dir; spec = body.model_dump(mode='json')
    policy(spec, spec['planned_start_date'])  # Reuse canonical numeric/risk validation.
    materials = resolve(var, spec)
    with database(var) as c:
        plan = store(c, 'PLAN', {'spec': spec, 'bindings': materials['bindings'],
            'scope': 'PREPARATION_ONLY_NOT_ACCOUNT_OR_AUTHORIZATION', **BOUNDARIES})
        check = store(c, 'CHECK', assessment(spec, materials, plan['id']))
    return {'plan': plan, 'check': check, **BOUNDARIES}


@router.get('/paper-forward-plans')
def list_plans(request: Request):
    with database(request.app.state.var_dir) as c:
        prepared_store(c)
        return {'items': [read(c, r[0], 'PLAN') for r in c.execute(
            "SELECT id FROM paper_forward_preparations WHERE kind='PLAN' ORDER BY created_at,id")], **BOUNDARIES}


@router.get('/paper-forward-plans/{identifier}')
def detail(identifier: str, request: Request):
    with database(request.app.state.var_dir) as c:
        plan = read(c, identifier, 'PLAN')
        items = [read(c, r[0]) for r in c.execute(
            'SELECT id FROM paper_forward_preparations WHERE parent_id=? ORDER BY created_at,id', (identifier,))]
    return {'plan': plan, 'records': items, 'records_are_historical_not_current_permission': True, **BOUNDARIES}


@router.post('/paper-forward-plans/{identifier}/checks', status_code=201)
@coordinated_mutation
def recheck(identifier: str, request: Request):
    owner(request); var = request.app.state.var_dir
    with database(var) as c:
        plan = read(c, identifier, 'PLAN')
    try:
        materials = bound_materials(var, plan)
        result = assessment(plan['content']['spec'], materials, identifier)
    except HTTPException as exc:
        result = {'plan_id': identifier, 'checked_at': clock(), 'status': 'BLOCKED',
                  'issues': [{'code': exc.detail.get('code', 'PAPER_MATERIALS_UNAVAILABLE'),
                              'action': '保留旧证据；补充或重新登记材料后明确创建新准备版本'}], **BOUNDARIES}
    with database(var) as c:
        return store(c, 'CHECK', result)


class DailyCheckInput(Strict):
    run_id: str = Field(pattern=r'^pagerun_[a-f0-9]{32}$')
    business_date: date
    purpose: Literal['HISTORICAL_BACKFILL', 'DAILY_REVIEW']


@router.post('/paper-forward-plans/{identifier}/daily-checks', status_code=201)
@coordinated_mutation
def daily_check(identifier: str, body: DailyCheckInput, request: Request):
    from .paper_daily import review_daily
    owner(request); var = request.app.state.var_dir
    with database(var) as c:
        plan = read(c, identifier, 'PLAN')
    checked_at = clock()
    content = review_daily(var, plan, body.model_dump(mode='json'), checked_at)
    with database(var) as c:
        record = store(c, 'DAILY_CHECK', content)
    return {**record, 'checked_at': checked_at,
            'retry_semantics': 'SAME_KEY_REPLAYS_HISTORY_NEW_KEY_RECHECKS',
            'historical_record_is_not_current_permission': True, **BOUNDARIES}


class RehearsalInput(Strict):
    assertion: Literal['SELF_AUTHORED_SYNTHETIC_REHEARSAL_ONLY']
    signal_date: date
    end_date: date


@router.post('/paper-forward-plans/{identifier}/rehearsals', status_code=201)
@coordinated_mutation
def rehearse(identifier: str, body: RehearsalInput, request: Request):
    owner(request); var = request.app.state.var_dir
    with database(var) as c:
        plan = read(c, identifier, 'PLAN')
    materials = bound_materials(var, plan); spec = plan['content']['spec']
    if (materials['source']['spec']['synthetic'] is not True or
            materials['rules'].get('provenance') != 'SYNTHETIC_ASSUMPTION' or
            materials['source']['spec'].get('license') != 'synthetic-engineering-only'):
        fail('PAPER_TEST_MATERIALS_REQUIRED', '演练仅接受明确合成材料；真实运行入口尚未启用', 403)
    start, end = body.signal_date.isoformat(), body.end_date.isoformat()
    if not materials['meta']['start_date'] <= start < end <= materials['meta']['end_date'] or (body.end_date - body.signal_date).days > 10:
        fail('PAPER_REHEARSAL_WINDOW', '演练须在暖机快照内，且限10个自然日', 422)
    rows = [r for r in materials['rows'] if start <= r['date'] <= end]
    decision = start + 'T' + spec['signal_time'] + ':00+08:00'
    batch = {'batch_id': identifier + '-fixed-rule', 'decision_time': decision, 'synthetic': True,
             'rows': [{'symbol': s, 'score': 0} for s in spec['symbols']]}
    account = AccountSnapshot.model_validate({'id': identifier, 'version': 1, 'as_of': decision,
        'cash_cny': spec['initial_cash'], 'frozen_cash_cny': '0.00', 'lots': []}).model_dump(mode='json')
    target = build_target(batch, policy(spec, end), account, rows, materials['reference'], materials['rules'])
    report = simulate_target(target, rows, materials['reference'], materials['rules'], end)
    # All publication records share the existing admission lock and one DB commit.
    fresh = bound_materials(var, plan)
    if fresh['bindings'] != materials['bindings']:
        fail('PAPER_MATERIALS_CHANGED', '演练期间输入发生变化，未发表')
    content = {'plan_id': identifier, 'request': body.model_dump(mode='json'),
        'bindings': materials['bindings'], 'status': 'COMPLETED_SYNTHETIC_REHEARSAL',
        'model_contract': 'FIXED_EQUAL_WEIGHT_NO_TRAINED_MODEL', 'target': target, 'report': report,
        'report_sha256': digest(report), 'warning': '仅测试材料上的盘后固定等权信号与后续日收盘价估算成交；不验证真实成交、策略盈利或前向观察',
        **BOUNDARIES}
    with database(var) as c:
        return store(c, 'REHEARSAL', content)
