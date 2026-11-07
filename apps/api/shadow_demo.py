"""Explicit synthetic teaching preparation; reuse existing publishers and guards."""
from pathlib import Path
import hashlib
from fastapi import APIRouter, Request, HTTPException
from pydantic import Field, field_validator
from .admission import coordinated_mutation
from .core import database, digest, require_running
from .first_trial import TrialInput, trial_inputs
from .portfolio_research import read_object, store_object

router = APIRouter()
BOUNDARIES = ['SELF_AUTHORED_SYNTHETIC_ONLY', 'BACKFILL_NOT_REAL_FORWARD', 'NO_AUTOMATIC_TRAINING_OR_DAILY_RUN',
              'FICTIONAL_CALENDAR_STATUS_LIMITS_AND_FEES', 'EXPLORATORY_NOT_STRATEGY_VALIDATION', 'LIVE_DISABLED']


def init_db(var):
    with database(var) as c:
        c.executescript('''CREATE TABLE IF NOT EXISTS shadow_demo_receipts(
            kind TEXT NOT NULL, identity TEXT NOT NULL, object_id TEXT NOT NULL UNIQUE,
            PRIMARY KEY(kind,identity));
            CREATE TRIGGER IF NOT EXISTS shadow_demo_receipt_update BEFORE UPDATE ON shadow_demo_receipts
            BEGIN SELECT RAISE(ABORT,'demo receipt immutable'); END;
            CREATE TRIGGER IF NOT EXISTS shadow_demo_receipt_delete BEFORE DELETE ON shadow_demo_receipts
            BEGIN SELECT RAISE(ABORT,'demo receipt immutable'); END;''')


def lookup(var, kind, identity):
    with database(var) as c:
        row = c.execute('SELECT object_id FROM shadow_demo_receipts WHERE kind=? AND identity=?', (kind, identity)).fetchone()
    if row is None:
        return None
    value = read_object(var, row[0], kind)
    key = 'preview_sha256' if kind == 'shadow_demo' else 'demo_id'
    if value['content'].get(key) != identity:
        fail('SHADOW_DEMO_RECEIPT_IDENTITY', '演示回执身份不一致，请保留现场核查')
    return value


def fail(code, message):
    raise HTTPException(409, {'code': code, 'message': message})


class DemoInput(TrialInput):
    pass


class Confirmation(DemoInput):
    expected_preview_sha256: str = Field(pattern='^[a-f0-9]{64}$')
    confirm_synthetic: bool = Field(strict=True)

    @field_validator('confirm_synthetic')
    @classmethod
    def confirmed(cls, value):
        if not value:
            raise ValueError('须明确确认自编合成数据与演示假设，不代表真实数据许可')
        return value


class BindInput(Confirmation):
    pass


def inputs(body):
    value = trial_inputs(body)
    value['training'] = {**value['raw'], 'name': '逐日入门：前60日合成训练',
                         'rows': [r for r in value['raw']['rows'] if r['date'] <= value['dates'][59]]}
    value['model'] = {'name': body.name + ' · 合成模型', 'factors': ['momentum', 'volume_ratio'],
                      'lookback': 2, 'horizon': 1, 'candidate_alphas': [.1, 1.]}
    value['daily_schedule'] = {'start_date': value['dates'][-3], 'end_date': value['dates'][-1],
                              'scheduled_time': '16:00', 'latest_decision_time': '16:00',
                              'late_policy': 'DEFER', 'max_data_age_seconds': 86400, 'max_sessions': 3}
    value['report_policy'] = {k: v for k, v in value['report_policy'].items() if k not in ('benchmark_mode', 'cost_policy')}
    # The walk-forward plan/final windows belong to the separate first-trial path.
    return {k: v for k, v in value.items() if k not in ('protocol', 'development_account', 'final_account')}


def preview_value(body):
    value = inputs(body)
    identity = {name: hashlib.sha256((Path(__file__).parent / name).read_bytes()).hexdigest()
                for name in ('shadow_demo.py', 'first_trial.py', 'data.py')}
    return {'preview_sha256': digest({'config': body.model_dump(), 'inputs': value, 'identity': identity}),
            'config': body.model_dump(), 'summary': {'synthetic': True, 'symbols': value['policy']['allowed_symbols'],
            'training_start': value['dates'][0], 'training_end': value['dates'][59],
            'training_rows': len(value['training']['rows']), 'observation_rows': len(value['raw']['rows']),
            'daily_dates': value['dates'][-3:], 'initial_cash': body.cash_cny},
            'protocol': {k: v for k, v in value.items() if k not in ('raw', 'training', 'dates')}, 'boundaries': BOUNDARIES}


def records(var, kind):
    with database(var) as c:
        ids = [r[0] for r in c.execute('SELECT id FROM portfolio_objects WHERE kind=? ORDER BY created_at,id LIMIT 201', (kind,))]
    if len(ids) > 200:
        fail('SHADOW_DEMO_HISTORY_LIMIT', '合成入门记录超过200条，请使用既有研究入口查询，不能隐藏旧记录')
    return [read_object(var, identifier, kind) for identifier in ids]


@router.post('/shadow-demos/preview')
def preview(body: DemoInput, request: Request):
    return preview_value(body)


@router.get('/shadow-demos')
def listing(request: Request):
    from .platform import shadow_compute_options
    return {'role': request.state.actor, 'compute': shadow_compute_options(request), 'items': records(request.app.state.var_dir, 'shadow_demo')}


@router.post('/shadow-demos/register', status_code=201)
@coordinated_mutation
def register(body: Confirmation, request: Request):
    var = request.app.state.var_dir
    require_running(var)
    config = DemoInput(**body.model_dump(exclude={'expected_preview_sha256', 'confirm_synthetic'}))
    checked = preview_value(config)
    if checked['preview_sha256'] != body.expected_preview_sha256:
        fail('SHADOW_DEMO_PREVIEW_CHANGED', '演示输入或实现已变化，请重新预览')
    with database(var):
        old = lookup(var, 'shadow_demo', checked['preview_sha256'])
        if old:
            return detail(old['id'], request)
    value = inputs(config)
    from .reference_data import import_reference, ReferenceImport
    from .data import import_dataset, DatasetImport
    from .models import create_experiment, ModelExperiment
    from .portfolio_engine import PortfolioPolicy, Rules
    from .portfolio_actions import ActionVersion, FlowVersion
    from .shadow_runtime import create_report_policy, ReportPolicy
    ref = import_reference(ReferenceImport.model_validate(value['reference']), request)
    datasets = {key: import_dataset(DatasetImport.model_validate({**value[key], 'reference_version_id': ref['id']}), request)
                for key in ('training', 'raw')}
    versions = {}
    for key, field, kind, cls in [('policy', 'policy_id', 'policy', PortfolioPolicy), ('rules', 'rules_id', 'rules', Rules),
                                ('actions', 'action_version_id', 'actions', ActionVersion), ('flows', 'flow_version_id', 'flows', FlowVersion)]:
        versions[field] = store_object(var, kind, cls.model_validate(value[key]).model_dump(mode='json'))['id']
    # Dependencies are immutable and reusable. Only the new model and its receipt
    # need one transaction; an interrupted preparation never starts a job.
    with database(var) as c:
        old = lookup(var, 'shadow_demo', checked['preview_sha256'])
        if old:
            return detail(old['id'], request)
        model = create_experiment(ModelExperiment.model_validate({**value['model'], 'dataset_id': datasets['training']['id']}), request)
        report = create_report_policy(ReportPolicy.model_validate(value['report_policy']), request)
        demo = store_object(var, 'shadow_demo', {'schema': 'synthetic-shadow-demo-v1', 'config': config.model_dump(),
            'preview_sha256': checked['preview_sha256'], 'summary': checked['summary'], 'model_id': model['id'],
            'training_dataset_id': datasets['training']['id'], 'observation_dataset_id': datasets['raw']['id'],
            'versions': {**versions, 'reference_version_id': ref['id'], 'report_policy_id': report['id']},
            'daily_schedule': value['daily_schedule'], 'schedule_policy': value['schedule'], 'exit_policy': value['exit_policy'],
            'boundaries': BOUNDARIES})
        c.execute('INSERT INTO shadow_demo_receipts VALUES(?,?,?)', ('shadow_demo', checked['preview_sha256'], demo['id']))
    return detail(demo['id'], request)


@router.get('/shadow-demos/{identifier}')
def detail(identifier: str, request: Request):
    from .models import _detail
    from .data_withdrawals import assert_dataset_active
    var = request.app.state.var_dir
    demo = read_object(var, identifier, 'shadow_demo')
    value = demo['content']
    blocked = None
    for dataset in (value['training_dataset_id'], value['observation_dataset_id']):
        try:
            assert_dataset_active(var, dataset)
        except HTTPException as exc:
            blocked = exc.detail
    binding = lookup(var, 'shadow_demo_binding', identifier)
    model = _detail(var, value['model_id'])
    return {**demo, 'model': {'id': model['id'], 'status': model['status'], 'job_id': model.get('job_id'), 'failure': model.get('failure')},
            'binding': binding['content'] if binding else None, 'source_block': blocked}


@router.post('/shadow-demos/{identifier}/bind', status_code=201)
@coordinated_mutation
def bind(identifier: str, body: BindInput, request: Request):
    from . import shadow_runtime as shadow
    from .models import _detail, verify_model_report_identity
    from .portfolio_engine import aware
    from .shadow_admission import admit_snapshot
    var = request.app.state.var_dir
    require_running(var)
    demo = detail(identifier, request); value = demo['content']
    config = body.model_dump(exclude={'expected_preview_sha256', 'confirm_synthetic'})
    if config != value['config'] or body.expected_preview_sha256 != value['preview_sha256']:
        fail('SHADOW_DEMO_CONFIRMATION_MISMATCH', '本次确认与原演示材料不符，不能改写已登记输入')
    if demo['binding']:
        return demo
    from .platform import shadow_compute_options
    if not shadow_compute_options(request)['session_synthetic_selectable']:
        fail('SHADOW_DEMO_MANAGED_REQUIRED', '须由Linux受管工作台所有者准备持续监督策略；不迁移旧目录或跳过平台限制')
    for dataset in (value['training_dataset_id'], value['observation_dataset_id']):
        admit_snapshot(var, dataset)
    report = _detail(var, value['model_id'])
    if report['status'] != 'COMPLETED':
        fail('SHADOW_MODEL_NOT_READY', '请先明确启动训练并等待完成；不会自动训练')
    model = verify_model_report_identity(var, report)
    if aware(model['information_available_at']) >= aware(value['summary']['daily_dates'][0] + 'T16:00:00+08:00'):
        fail('SHADOW_DEMO_MODEL_TIME', '模型信息尚未在演示决策前可得，不能提前使用')
    # All account, strategy, observation and binding facts use business.sqlite.
    # A failed bind rolls back every one; existing accounts are never selected.
    with database(var) as c:
        old = lookup(var, 'shadow_demo_binding', identifier)
        if old:
            return detail(identifier, request)
        account = shadow.create_account(shadow.AccountInput(name=config['name'] + ' · 合成账户', mode='BACKFILL', initial_cash=config['cash_cny']), request)
        strategy = shadow.create_strategy(shadow.StrategyInput(account_id=account['id'], name=config['name'],
            compute_mode='SESSION_SYNTHETIC', model_experiment_id=value['model_id'], **value['versions'],
            daily_schedule=value['daily_schedule'], schedule_policy=value['schedule_policy'], exit_policy=value['exit_policy']), request)
        shadow.observe(shadow.ObserveInput(strategy_version=strategy['id'], snapshot_id=value['observation_dataset_id']), request)
        binding = store_object(var, 'shadow_demo_binding', {'demo_id': identifier, 'account_id': account['id'],
            'strategy_id': strategy['id'], 'snapshot_id': value['observation_dataset_id'], 'real_forward_days': 0, 'live_enabled': False})
        c.execute('INSERT INTO shadow_demo_receipts VALUES(?,?,?)', ('shadow_demo_binding', identifier, binding['id']))
    return detail(identifier, request)
