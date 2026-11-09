"""Explicit synthetic first use, reusing the existing intake and paper guards."""
import base64
import json
from decimal import Decimal
from pathlib import Path

from fastapi import APIRouter, Request
from pydantic import Field, ValidationError, field_validator

from . import paper_forward as paper, data_continuity as paging
from .admission import coordinated_mutation
from .core import database, digest
from .first_trial import TrialInput, trial_inputs
from .portfolio_research import store_object
from .portfolio_engine import Rules
from .reference_data import ReferenceImport, import_reference

router = APIRouter()
SYMBOLS = ['SH.600000', 'SZ.000001']
BOUNDARY = {'synthetic': True, **paper.BOUNDARIES}
REHEARSAL = {'assertion': 'SELF_AUTHORED_SYNTHETIC_REHEARSAL_ONLY',
             'signal_date': '2025-01-02', 'end_date': '2025-01-06'}
NOTES = ['全部价格、日历、证券状态、涨跌停与费用均为项目自编假设，不是市场事实或券商费率。',
         '原件接收记录实际当前时间；历史可用时点是合成假设，不能用于每日前向准入或增加真实观察日。',
         '准备只登记材料与准备单，不运行、不创建执行账户、不连接行情或发送订单。',
         '演练须另行确认；采用盘后固定等权信号与后续日收盘价、日成交量事后估算，不证明实际成交或策略盈利。',
         '登记分阶段保留不可变依赖；失败可能已保存部分材料。结果未知时只能查询和核对原请求，不保证自动续作，不删除或覆盖。',
         'Windows 原生与浏览器体验未验收；真实准入和实盘仍关闭。']


class StarterInput(paper.Strict):
    name: str = Field(min_length=1, max_length=80)
    initial_cash: str
    cash_buffer: str
    max_participation: str
    slippage_bps: str

    @field_validator('name')
    @classmethod
    def name_text(cls, value):
        if not value.strip(): raise ValueError('名称不能为空白')
        return value.strip()


class Confirm(StarterInput):
    expected_preview_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    confirm_synthetic: bool = Field(strict=True)

    @field_validator('confirm_synthetic')
    @classmethod
    def confirmed(cls, value):
        if not value: raise ValueError('须明确确认全部为合成材料')
        return value


def config(body):
    values = {k: getattr(body, k) for k in StarterInput.model_fields}
    # Reuse exactly the existing amount, universe and portfolio constraints.
    try:
        spec = paper.PlanInput(**values, source_version_id='srcv_'+'0'*24,
            warmup_dataset_id='preview-only', rules_id='pf_rules_'+'0'*24,
            symbols=SYMBOLS, planned_start_date='2025-01-07').model_dump(mode='json')
    except ValidationError:
        paper.fail('PAPER_STARTER_INPUT_INVALID', '虚拟资金须为正且不超过100万元；参数不符合纸面准备约束', 422)
    paper.policy(spec, REHEARSAL['end_date'])
    return {k: spec[k] for k in values}


def materials():
    """A bounded subset of the existing self-authored generator, not a new feed."""
    value = trial_inputs(TrialInput())
    rows = [r for r in value['raw']['rows'] if r['symbol'] in SYMBOLS and r['date'] <= REHEARSAL['end_date']]
    for row in rows:
        row.pop('amount_cny', None)
        # Do not transport the generator's empty ingestion placeholder:
        # the existing receiver records the actual server receipt time.
        row.pop('ingested_at', None)
        row.update(amount=str(Decimal(row['close']) * row['volume']), price_type='raw')
    ref = value['reference']
    ref.update(name='两证券纸面入门：自编参考', source='paper-starter-synthetic-v1',
               source_version='1', source_document='fixture://paper-starter/v1', coverage_end='2025-01-07')
    ref['instruments'] = [r for r in ref['instruments'] if r['exchange']+'.'+r['local_code'] in SYMBOLS]
    ref['calendar'] = [r for r in ref['calendar'] if r['date'] <= '2025-01-07']
    rules = value['rules']; rules['id'] = 'paper-starter-synthetic-rules'
    for rule in rules['rules']:
        rule.update(symbols=SYMBOLS, effective_to='2025-01-08')
    if len(rows) != 6 or {r['date'] for r in rows} != {'2025-01-02', '2025-01-03', '2025-01-06'}:
        paper.fail('PAPER_STARTER_GENERATOR_CHANGED', '固定样例范围已变化，必须重新核验实现')
    return {'rows': rows, 'reference': ref, 'rules': rules}


def preview_value(body):
    normalized = config(body); generated = materials()
    identity = {'generator': digest(Path(__file__).read_bytes()), 'first_trial': digest(Path(__file__).with_name('first_trial.py').read_bytes()),
                'paper_engine': paper.engine_identity()}
    return {'schema': 'paper-synthetic-starter-preview-v1', 'config': normalized,
        'preview_sha256': digest({'config': normalized, 'materials': generated, 'identity': identity, 'rehearsal': REHEARSAL}),
        'materials_sha256': digest(generated), 'summary': {'symbols': SYMBOLS, 'warmup_start': '2025-01-02',
            'warmup_end': '2025-01-06', 'planned_start_date': '2025-01-07', 'row_count': 6,
            'synthetic': True, 'initial_cash': normalized['initial_cash'], 'strategy': 'FIXED_EQUAL_WEIGHT_V1'},
        'rehearsal_request': REHEARSAL, 'rules': generated['rules'], 'notes': NOTES, **BOUNDARY}


def registration(c, record, duplicate):
    plan = paper.read(c, record['content']['plan_id'], 'PLAN')
    check = paper.read(c, record['content']['check_id'], 'CHECK')
    if check['content']['plan_id'] != plan['id']:
        paper.fail('PAPER_STARTER_INTEGRITY', '准备单与检查记录归属不符')
    return {'schema': 'paper-synthetic-starter-registration-v1', 'starter': record, 'plan': plan, 'check': check,
            'rehearsal_request': record['content']['rehearsal_request'], 'already_registered': duplicate, **BOUNDARY}


def starters(c):
    paper.prepared_store(c)
    count, size = paper.storage_usage(c)
    if count > paper.MAX_RECORDS or size > paper.MAX_TOTAL_BYTES:
        paper.fail('PAPER_PREPARATION_CAPACITY', '准备记录超过有界容量，未截断历史')
    return [paper.read(c, r[0], 'STARTER') for r in c.execute(
        "SELECT id FROM paper_forward_preparations WHERE kind='STARTER' ORDER BY created_at,id")]


@router.get('/paper-synthetic-starter/status')
@coordinated_mutation
def status(request: Request):
    from .platform import controls
    control = controls(request)
    with database(request.app.state.var_dir) as c:
        return {'schema': 'paper-synthetic-starter-status-v1', 'role': request.state.actor,
            'stopped': control['stopped'], 'items': [registration(c, r, True) for r in starters(c)],
            'items_are_historical_not_current_permission': True, **BOUNDARY}


@router.post('/paper-synthetic-starter/preview')
def preview(body: StarterInput, request: Request):
    if request.state.actor != 'owner': paper.fail('PAPER_OWNER_REQUIRED', '仅本地所有者可准备合成入门', 403)
    return preview_value(body)


@router.post('/paper-synthetic-starter/register', status_code=201)
@coordinated_mutation
def register(body: Confirm, request: Request):
    paper.owner(request)
    var = request.app.state.var_dir; checked = preview_value(body)
    if checked['preview_sha256'] != body.expected_preview_sha256:
        paper.fail('PAPER_STARTER_PREVIEW_CHANGED', '参数、样例或实现变化，请重新预览并确认')
    with database(var) as c:
        for old in starters(c):
            if old['content']['preview_sha256'] == checked['preview_sha256']:
                result = registration(c, old, True)
                paper.bound_materials(var, result['plan'])
                return result
        count, _ = paper.storage_usage(c)
        if count + 3 > paper.MAX_RECORDS:
            paper.fail('PAPER_PREPARATION_CAPACITY', '准备单、检查与入门回执额度不足，未开始登记')
    value = materials(); material_sha = digest(value)
    if material_sha != checked['materials_sha256']:
        paper.fail('PAPER_STARTER_MATERIALS_CHANGED', '生成材料变化，未开始登记')
    # Deliberately separate immutable publication stages; no false all-or-nothing claim.
    ref = import_reference(ReferenceImport.model_validate(value['reference']), request)
    source = paging.create_source(paging.SourceVersion.model_validate({
        'source_id': 'paper-starter-self-authored-v1', 'version': material_sha,
        'mode': 'SYNTHETIC_PAGED', 'source': 'fixture://paper-starter/v1', 'license': 'synthetic-engineering-only',
        'synthetic': True, 'reference_version_id': ref['id'],
        'units': {'volume': 'shares', 'amount': 'CNY', 'price': 'CNY_PER_SHARE'}, 'expires_at': '2099-01-01T00:00:00Z',
        'license_evidence': {'title': '项目自编示例，非供应商授权', 'source_reference': 'fixture://paper-starter/v1',
            'declared_holder': 'project-authored synthetic generator', 'declared_uses': 'software rehearsal only',
            'text': 'Self-authored synthetic software example. No provider rights, real market facts or trading permission.',
            'retention_assertion': 'USER_DECLARES_RIGHT_TO_STORE_FOR_REVIEW'}}), request)
    _, state = paging.source_state(var, source['id'])
    if state['state'] != 'ACTIVE' or state['expired'] or state['event_id'] is not None:
        paper.fail('PAPER_STARTER_SOURCE_CHANGED', '示例来源已撤回、过期或变更，不能自动恢复或另建来源绕过')
    raw = json.dumps(value['rows'], sort_keys=True, ensure_ascii=True, allow_nan=False).encode('ascii')
    run = paging.create_run(paging.RunCreate.model_validate({'source_version_id': source['id'],
        'name': '两证券自编纸面入门历史样例', 'scope_id': 'paper-starter-'+material_sha,
        'start_date': '2025-01-02', 'end_date': '2025-01-06', 'max_raw_bytes': len(raw),
        'pages': [{'sequence': 0, 'input_cursor': 'first', 'next_cursor': None,
                   'raw_sha256': digest(raw), 'declared_rows': 6, 'format': 'json', 'is_last': True}]}),
        request, idempotency_key='paper-starter-'+material_sha)
    paging.eligible(var, paging.get_run(var, run['id']))
    if not paging.receipt(var, run['id'], 0, optional=True):
        paging.accept_page(run['id'], 0, paging.PageInput(input_cursor='first', format='json',
            content_base64=base64.b64encode(raw).decode('ascii')), request)
    published = paging.publish_run(run['id'], request)
    rules = store_object(var, 'rules', Rules.model_validate(value['rules']).model_dump(mode='json'))
    plan_body = paper.PlanInput(**checked['config'], source_version_id=source['id'], warmup_dataset_id=published['dataset_id'],
        rules_id=rules['id'], symbols=SYMBOLS, planned_start_date='2025-01-07')
    with database(var) as c:
        prepared = paper.create_plan(plan_body, request)
        saved = paper.store(c, 'STARTER', {'plan_id': prepared['plan']['id'], 'check_id': prepared['check']['id'],
            'preview_sha256': checked['preview_sha256'], 'config': checked['config'],
            'materials_sha256': material_sha, 'rehearsal_request': REHEARSAL, **BOUNDARY})
        return registration(c, saved, False)
