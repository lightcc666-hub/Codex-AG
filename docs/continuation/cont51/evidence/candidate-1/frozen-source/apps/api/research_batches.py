"""Bounded deterministic exit-policy grids; no LLM, generated code or promotion."""
from __future__ import annotations

import hashlib
import itertools
import json
import sqlite3
import time
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

from . import quant
from .core import database, db, digest, now, require_running, uid
from .data import get_dataset_manifest, load_rows

router = APIRouter()
VERSION = 'deterministic-exit-grid-v1'
MAX_ROWS = 20000
MAX_DATES = 500
MAX_SECONDS = 30


def fail(code, message, status=409):
    raise HTTPException(status, {'code': code, 'message': message})


class BatchInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=1, max_length=120)
    experiment_id: str = Field(min_length=1, max_length=100)
    component: Literal['exit'] = 'exit'
    holding_days: list[Annotated[StrictInt, Field(ge=1, le=252)]] = Field(default_factory=lambda: [3, 5, 10], min_length=1, max_length=8)
    stop_losses: list[str] = Field(default_factory=lambda: ['0.05', '0.08'], min_length=1, max_length=8)
    max_candidates: Annotated[StrictInt, Field(ge=1, le=8)] = 8

    @field_validator('holding_days')
    @classmethod
    def unique_days(cls, values):
        if len(values) != len(set(values)):
            raise ValueError('持有期参数不能重复')
        return sorted(values)

    @field_validator('stop_losses')
    @classmethod
    def valid_stops(cls, values):
        normalized = []
        for value in values:
            try:
                number = Decimal(value)
            except Exception as exc:
                raise ValueError('止损参数必须是十进制字符串') from exc
            if not number.is_finite() or not 0 <= number <= 1:
                raise ValueError('止损参数必须在零与一之间')
            normalized.append(format(number.normalize(), 'f'))
        if len(set(normalized)) != len(normalized):
            raise ValueError('止损参数不能重复')
        return sorted(normalized, key=Decimal)

    @model_validator(mode='after')
    def bounded_grid(self):
        if len(self.holding_days) * len(self.stop_losses) > self.max_candidates:
            raise ValueError('参数组合超过 max_candidates 预算；最多允许 8 个候选')
        return self


def init_db(var_dir):
    with database(var_dir) as c:
        c.execute('''CREATE TABLE IF NOT EXISTS research_batches(
          id TEXT PRIMARY KEY,name TEXT NOT NULL,experiment_id TEXT NOT NULL REFERENCES experiments(id),
          status TEXT NOT NULL,config TEXT NOT NULL,manifest TEXT NOT NULL,manifest_hash TEXT NOT NULL,
          job_id TEXT UNIQUE,result TEXT,created_at TEXT NOT NULL,completed_at TEXT)''')
        c.execute('''CREATE TABLE IF NOT EXISTS research_batch_budgets(
          batch_id TEXT PRIMARY KEY REFERENCES research_batches(id),limit_attempts INTEGER NOT NULL,
          reserved_attempts INTEGER NOT NULL DEFAULT 0,actual_attempts INTEGER,
          status TEXT NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL)''')
        c.execute('''CREATE TRIGGER IF NOT EXISTS research_batch_config_immutable BEFORE UPDATE OF config,manifest,manifest_hash,experiment_id ON research_batches
          BEGIN SELECT RAISE(ABORT,'research batch manifest is immutable'); END''')
        c.execute('''CREATE TRIGGER IF NOT EXISTS research_batch_result_immutable BEFORE UPDATE OF result ON research_batches
          WHEN OLD.result IS NOT NULL AND NEW.result IS NOT OLD.result BEGIN SELECT RAISE(ABORT,'research batch result is immutable'); END''')


def _find(c, batch_id):
    row = c.execute('SELECT * FROM research_batches WHERE id=?', (batch_id,)).fetchone()
    if row is None:
        fail('RESEARCH_BATCH_NOT_FOUND', '研究批次不存在', 404)
    return row


def _budget(c, batch_id):
    row = c.execute('SELECT * FROM research_batch_budgets WHERE batch_id=?', (batch_id,)).fetchone()
    return dict(row)


def _decode(c, row, include_result=False):
    value = dict(row)
    value['config'] = json.loads(value['config'])
    value['manifest'] = json.loads(value['manifest'])
    if include_result:
        value['result'] = json.loads(value['result']) if value['result'] else None
    else:
        value.pop('result', None)
    value['budget'] = _budget(c, row['id'])
    if row['job_id']:
        job = c.execute('SELECT status,error,cancel_requested FROM jobs WHERE id=?', (row['job_id'],)).fetchone()
        value['job_status'] = job['status'] if job else 'UNKNOWN'
        value['job_error'] = job['error'] if job else None
        if job and not row['result']:
            value['status'] = job['status']
    value['method'] = 'DETERMINISTIC_PARAMETER_GRID'
    value['llm_used'] = False
    value['research_conclusion'] = 'INCONCLUSIVE'
    return value


def _engine_identity():
    return {'quant_identity': quant._source_identity(),
            'batch_code_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'batch_version': VERSION}


def _assert_identity(manifest):
    current = _engine_identity()
    expected = manifest['engine_identity']
    for key in ('code_sha256', 'dependency_lock_sha256', 'environment_hash'):
        if current['quant_identity'][key] != expected['quant_identity'][key]:
            raise ValueError('RESEARCH_ENVIRONMENT_CHANGED: 代码、依赖或运行环境改变，请创建新批次')
    if current['batch_code_sha256'] != expected['batch_code_sha256']:
        raise ValueError('RESEARCH_ENVIRONMENT_CHANGED: 批次执行器发生变化')


def _validate_baseline(experiment, identity):
    for key in ('code_sha256', 'dependency_lock_sha256', 'environment_hash'):
        if experiment['manifest'].get(key) != identity['quant_identity'][key]:
            fail('BASELINE_ENVIRONMENT_CHANGED', '基线代码或依赖与当前环境不一致，请先创建新实验')
    if digest(experiment['manifest']) != experiment['manifest_hash']:
        fail('BASELINE_MANIFEST_CHANGED', '基线清单摘要校验失败')


@router.post('/research-batches', status_code=201)
def create_batch(body: BatchInput, request: Request):
    require_running(request.app.state.var_dir)
    with db(request) as c:
        experiment = quant._decode(quant._find(c, body.experiment_id))
        identity = _engine_identity()
        _validate_baseline(experiment, identity)
        data = get_dataset_manifest(request.app.state.var_dir, experiment['dataset_id'])
        if data.get('sha256') != experiment['manifest']['data_hash']:
            fail('DATA_HASH_CHANGED', '基线数据摘要发生变化')
        if data['row_count'] > MAX_ROWS:
            fail('RESEARCH_ROW_BUDGET', f'研究批次最多允许 {MAX_ROWS} 行，请缩小数据快照')
        batch_id = uid('batch')
        config = body.model_dump()
        combinations = [{'holding_days': day, 'stop_loss': stop} for day, stop in itertools.product(body.holding_days, body.stop_losses)]
        manifest = {
            'version': VERSION, 'component': 'exit', 'baseline_experiment_id': experiment['id'],
            'baseline_manifest': experiment['manifest'], 'baseline_manifest_hash': experiment['manifest_hash'],
            'baseline_config': experiment['config'], 'dataset_id': experiment['dataset_id'],
            'data_hash': experiment['manifest']['data_hash'], 'synthetic': experiment['manifest']['synthetic'],
            'engine_identity': identity, 'candidates': combinations,
            'evaluation_scope': 'EARLY_CHRONOLOGICAL_PREFIX_ONLY',
            'selection_fraction': experiment['config']['train_ratio'],
            'comparison_method': 'full_portfolio', 'fixed_entry_attribution': False,
            'protected_holdout': False, 'final_tail_used_for_candidate_evaluation': False,
            'budgets': {'max_candidates': body.max_candidates, 'candidate_count': len(combinations),
                        'max_rows': MAX_ROWS, 'max_dates': MAX_DATES, 'max_seconds': MAX_SECONDS,
                        'max_simulations': len(combinations) + 1, 'external_calls': 0},
            'candidate_parameters': ['holding_days', 'stop_loss'], 'llm_used': False,
            'promotion_allowed': False, 'created_at': now(),
        }
        created = now()
        c.execute('INSERT INTO research_batches VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                  (batch_id, body.name, body.experiment_id, 'DRAFT', json.dumps(config), json.dumps(manifest, ensure_ascii=False),
                   digest(manifest), None, None, created, None))
        c.execute('INSERT INTO research_batch_budgets VALUES(?,?,?,?,?,?,?)',
                  (batch_id, body.max_candidates, 0, None, 'UNRESERVED', created, created))
        return _decode(c, _find(c, batch_id))


@router.get('/research-batches')
def list_batches(request: Request):
    with db(request) as c:
        return {'items': [_decode(c, row) for row in c.execute('SELECT * FROM research_batches ORDER BY created_at DESC LIMIT 200').fetchall()]}


@router.get('/research-batches/{batch_id}')
def get_batch(batch_id: str, request: Request):
    with db(request) as c:
        return _decode(c, _find(c, batch_id))


@router.post('/research-batches/{batch_id}/runs', status_code=202)
def run_batch(batch_id: str, request: Request):
    from .jobs import decode as decode_job, enqueue
    with db(request) as c:
        row = _find(c, batch_id)
        if row['job_id']:
            previous = c.execute('SELECT * FROM jobs WHERE id=?', (row['job_id'],)).fetchone()
            return {**decode_job(previous), 'job_id': previous['id'], 'batch_id': batch_id, 'existing': True}
        require_running(request.app.state.var_dir)
        manifest = json.loads(row['manifest'])
        try:
            _assert_identity(manifest)
        except ValueError as exc:
            fail('RESEARCH_ENVIRONMENT_CHANGED', str(exc))
        from .research_failures import admission, consume
        admission(c, request.app.state.var_dir, row)
        budget = _budget(c, batch_id)
        needed = manifest['budgets']['max_candidates']
        if budget['status'] != 'UNRESERVED' or budget['limit_attempts'] - budget['reserved_attempts'] < needed:
            fail('RESEARCH_BUDGET_EXHAUSTED', '候选尝试预算不足或已被占用')
        c.execute("UPDATE research_batch_budgets SET reserved_attempts=?,status='RESERVED',updated_at=? WHERE batch_id=?",
                  (needed, now(), batch_id))
        job = enqueue(request, 'research_batch', {'batch_id': batch_id})
        c.execute("UPDATE research_batches SET status='QUEUED',job_id=? WHERE id=?", (job['id'], batch_id))
        consume(c, batch_id, job['id'])
        return {**job, 'job_id': job['id'], 'batch_id': batch_id, 'existing': False}


@router.get('/research-batches/{batch_id}/report')
def get_report(batch_id: str, request: Request):
    with db(request) as c:
        row = _find(c, batch_id)
        if not row['result']:
            fail('RESEARCH_REPORT_NOT_READY', '批次报告尚未发布，请查看任务和候选预算状态')
        return json.loads(row['result'])


def _read_batch(var_dir, batch_id):
    conn = sqlite3.connect(f'file:{Path(var_dir) / "business.sqlite"}?mode=ro', uri=True)
    conn.row_factory = sqlite3.Row
    try:
        row = dict(_find(conn, batch_id))
        row['manifest'] = json.loads(row['manifest'])
        row['config'] = json.loads(row['config'])
        row['budget'] = _budget(conn, batch_id)
        if row['job_id']:
            job = conn.execute('SELECT status,cancel_requested,attempt FROM jobs WHERE id=?', (row['job_id'],)).fetchone()
            if job and (job['cancel_requested'] or job['status'] == 'CANCELLED'):
                raise ValueError('RESEARCH_BATCH_CANCELLED: 批次已请求取消')
            if job and job['attempt'] > 1:
                raise ValueError('RESEARCH_RETRY_BLOCKED: 旧尝试资源状态未知，禁止自动重跑整批消耗预算')
        return row
    finally:
        conn.close()


def _cancelled(var_dir, batch_id):
    try:
        _read_batch(var_dir, batch_id)
        return False
    except ValueError as exc:
        if str(exc).startswith('RESEARCH_BATCH_CANCELLED'):
            return True
        raise


def _comparison(candidate, baseline):
    directions = {'total_return': 1, 'max_drawdown': -1, 'total_fees': -1, 'turnover': -1}
    changes = {}
    for key, favorable_direction in directions.items():
        if candidate.get(key) is None or baseline.get(key) is None:
            changes[key] = {'delta': None, 'direction': 'UNKNOWN'}
            continue
        delta = Decimal(str(candidate[key])) - Decimal(str(baseline[key]))
        changes[key] = {'delta': format(delta, 'f'), 'direction': 'UNCHANGED' if not delta else 'IMPROVED' if delta * favorable_direction > 0 else 'DETERIORATED'}
    return changes


def execute_batch(payload, var_dir):
    """Worker read-only execution; publication and accounting belong to API."""
    started = time.monotonic()
    batch = _read_batch(var_dir, payload['batch_id'])
    manifest = batch['manifest']
    if digest(manifest) != batch['manifest_hash']:
        raise ValueError('BATCH_MANIFEST_CHANGED: 批次清单摘要校验失败')
    _assert_identity(manifest)
    if batch['budget']['status'] not in ('RESERVED', 'SETTLED') or batch['budget']['reserved_attempts'] < len(manifest['candidates']):
        raise ValueError('RESEARCH_BUDGET_EXHAUSTED: 无有效候选预算预留')
    metadata = get_dataset_manifest(var_dir, manifest['dataset_id'])
    if metadata.get('sha256') != manifest['data_hash']:
        raise ValueError('DATA_HASH_CHANGED: 批次数据与冻结清单不一致')
    rows = load_rows(var_dir, manifest['dataset_id'], include_revisions=True)
    if len(rows) > MAX_ROWS:
        raise ValueError('RESEARCH_ROW_BUDGET: 数据行数超过冻结预算')
    dates = sorted({row['date'] for row in rows})
    if len(dates) > MAX_DATES:
        raise ValueError('RESEARCH_DATE_BUDGET: 日期数超过冻结预算')
    prefix_count = int(len(dates) * manifest['selection_fraction'])
    if prefix_count < max(3, manifest['baseline_config']['lookback'] + 2) or prefix_count >= len(dates):
        raise ValueError('RESEARCH_SAMPLE_INSUFFICIENT: 早期搜索区间样本不足')
    cutoff = dates[prefix_count - 1]
    selection_rows = [row for row in rows if row['date'] <= cutoff]
    baseline = quant.simulate(selection_rows, dict(manifest['baseline_config']), manifest['synthetic'])
    candidates = []
    attempts = 0
    for index, parameters in enumerate(manifest['candidates']):
        candidate = {'id': f'candidate_{index + 1:02}', 'parameters': parameters, 'status': 'NOT_STARTED',
                     'error': None, 'metrics': None, 'comparison': None, 'result': None}
        if _cancelled(var_dir, batch['id']):
            candidate.update(status='CANCELLED', error={'code': 'CANCELLED_AT_SAFE_POINT', 'message': '下一候选开始前确认取消'})
        elif time.monotonic() - started > MAX_SECONDS:
            candidate.update(status='BUDGET_EXHAUSTED', error={'code': 'TIME_BUDGET_EXHAUSTED', 'message': '已达到批次运行时长上限，停止新候选'})
        elif attempts >= manifest['budgets']['max_candidates']:
            candidate.update(status='BUDGET_EXHAUSTED', error={'code': 'CANDIDATE_BUDGET_EXHAUSTED', 'message': '候选尝试预算耗尽'})
        else:
            attempts += 1
            candidate_config = {**manifest['baseline_config'], **parameters}
            try:
                result = quant.simulate(selection_rows, candidate_config, manifest['synthetic'])
                candidate.update(status='SUCCEEDED', metrics=result['metrics'], result=result,
                                 comparison=_comparison(result['metrics'], baseline['metrics']))
            except Exception as exc:
                candidate.update(status='FAILED', error={'code': type(exc).__name__, 'message': str(exc)[:300] or '候选执行失败；失败候选保留'})
        candidates.append(candidate)
    warnings = [
        '确定性白名单参数网格搜索；没有调用大模型，没有生成或执行任意代码',
        '只评价冻结数据的早期日期区间，末段未参与候选仿真；不宣称该末段是隔离保留集',
        '比较口径为完整组合路径，退出参数可能改变后续入场，不是固定入场事件的卖出贡献归因',
        '保留全部候选、失败及退化结果；不选冠军，不自动晋级或启用交易',
        '运行时间在候选边界检查，不保证中断正在运行的单个确定性仿真',
    ]
    if manifest['synthetic']:
        warnings.append('数据为合成夹具，不能用于市场有效性判断')
    result = {
        'batch_id': batch['id'], 'manifest_hash': batch['manifest_hash'], 'manifest': manifest,
        'status': 'COMPLETED_WITH_FAILURES' if any(candidate['status'] != 'SUCCEEDED' for candidate in candidates) else 'COMPLETED',
        'method': 'DETERMINISTIC_PARAMETER_GRID', 'llm_used': False, 'research_conclusion': 'INCONCLUSIVE',
        'comparison_method': 'full_portfolio', 'fixed_entry_attribution': False, 'promotion_allowed': False,
        'selection_window': {'start': dates[0], 'end': cutoff, 'dates': prefix_count, 'rows': len(selection_rows)},
        'excluded_tail': {'start': dates[prefix_count], 'end': dates[-1], 'dates': len(dates) - prefix_count,
                          'used_for_candidate_evaluation': False, 'protected_holdout': False},
        'baseline': {'config': manifest['baseline_config'], 'metrics': baseline['metrics'], 'result': baseline},
        'candidates': candidates, 'budget': {'reserved_attempts': batch['budget']['reserved_attempts'], 'actual_attempts': attempts,
                                            'baseline_attempts': 1, 'external_calls': 0, 'external_cost': '0.00'},
        'counts': {state: sum(item['status'] == state for item in candidates) for state in ('SUCCEEDED', 'FAILED', 'BUDGET_EXHAUSTED', 'CANCELLED')},
        'warnings': warnings,
    }
    result['result_hash'] = digest(result)
    return result


def publish_batch(payload, result, var_dir):
    with database(var_dir) as c:
        row = _find(c, payload['batch_id'])
        if result.get('batch_id') != row['id'] or result.get('manifest_hash') != row['manifest_hash']:
            raise ValueError('批次结果身份不匹配')
        if result.get('result_hash') != digest({key: value for key, value in result.items() if key != 'result_hash'}):
            raise ValueError('批次结果摘要校验失败')
        if row['result']:
            previous = json.loads(row['result'])
            if previous['result_hash'] != result['result_hash']:
                raise ValueError('不可变批次已发布不同结果；禁止覆盖')
            return previous
        if row['job_id']:
            job = c.execute('SELECT cancel_requested,status FROM jobs WHERE id=?', (row['job_id'],)).fetchone()
            if job and (job['cancel_requested'] or job['status'] in ('CANCELLED', 'FAILED')):
                raise ValueError('已取消或失败的批次不得发布结果')
        manifest = json.loads(row['manifest'])
        _assert_identity(manifest)
        if digest(result.get('manifest')) != row['manifest_hash']:
            raise ValueError('批次冻结清单不匹配')
        expected = manifest['candidates']
        received = result.get('candidates', [])
        if len(received) != len(expected) or any(item.get('parameters') != candidate for item, candidate in zip(received, expected)):
            raise ValueError('不得遗漏、增补或更改冻结候选')
        if any(item.get('status') not in ('SUCCEEDED', 'FAILED', 'BUDGET_EXHAUSTED', 'CANCELLED') for item in received):
            raise ValueError('候选状态不在允许集合')
        actual = sum(item['status'] in ('SUCCEEDED', 'FAILED') for item in received)
        budget = _budget(c, row['id'])
        if result['budget']['actual_attempts'] != actual or actual > budget['reserved_attempts']:
            raise ValueError('批次尝试计数超过预留或不匹配')
        if result.get('research_conclusion') != 'INCONCLUSIVE' or result.get('promotion_allowed') is not False or result.get('llm_used') is not False:
            raise ValueError('批次结果不得伪造模型调用、研究结论或晋级授权')
        published = {**result, 'published_at': now()}
        c.execute("UPDATE research_batches SET status=?,result=?,completed_at=? WHERE id=?",
                  (result['status'], json.dumps(published, ensure_ascii=False), published['published_at'], row['id']))
        c.execute("UPDATE research_batch_budgets SET actual_attempts=?,status='SETTLED',updated_at=? WHERE batch_id=?",
                  (actual, published['published_at'], row['id']))
        return published
