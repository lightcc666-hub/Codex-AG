"""Deterministic, bounded daily research simulator. No broker or external model access."""
from __future__ import annotations
import hashlib
import json
import math
import os
import sqlite3
import statistics
import subprocess
import sys
from importlib.metadata import version
from collections import defaultdict
from datetime import datetime, time
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Request, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from .core import database, db, digest, now, uid

router = APIRouter()
D = Decimal
CENT = D('0.01')
SHANGHAI = ZoneInfo('Asia/Shanghai')
EVALUATOR_VERSION = 'daily-decimal-v1'
RULE_VERSION = 'mainboard-shadow-estimate-v1'


def money(value):
    return format(D(value).quantize(CENT, rounding=ROUND_HALF_UP), '.2f')


def ratio(value):
    if value is None or not math.isfinite(float(value)):
        return None
    return format(D(str(value)).quantize(D('0.00000001')), '.8f')


def fail(code, message, status=422):
    raise HTTPException(status, {'code': code, 'message': message})


class ExperimentInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=1, max_length=120)
    dataset_id: str = Field(min_length=1, max_length=100)
    configuration_version_id: str | None = Field(default=None,max_length=100)
    strategy: Literal['momentum', 'equal_weight', 'cash'] = 'momentum'
    initial_cash: str = '100000.00'
    lookback: int = Field(default=5, ge=1, le=252, strict=True)
    top_n: int = Field(default=2, ge=1, le=100, strict=True)
    holding_days: int = Field(default=5, ge=1, le=252, strict=True)
    stop_loss: str = '0.08'
    commission_rate: str = '0.0003'
    minimum_commission: str = '5.00'
    stamp_tax: str = '0.0005'
    fee_model: Literal['legacy_fixed_v1','cn_a_history_v1'] = 'legacy_fixed_v1'
    transfer_fee_treatment: Literal['separate','included_in_commission'] = 'separate'
    slippage_bps: str = '5'
    train_ratio: float = Field(default=0.6, ge=0.1, le=0.9, allow_inf_nan=False)
    max_participation: str = '0.01'
    annualization_days: int = Field(default=252, ge=1, le=366, strict=True)

    @model_validator(mode='after')
    def fee_contract(self):
        from .historical_fees import from_config
        from_config(self.model_dump())
        return self

    @field_validator('initial_cash', 'stop_loss', 'commission_rate', 'minimum_commission', 'stamp_tax', 'slippage_bps', 'max_participation')
    @classmethod
    def valid_decimal(cls, value, info):
        try:
            number = D(value)
        except Exception:
            raise ValueError('必须为有限十进制字符串')
        if not number.is_finite() or number < 0:
            raise ValueError('金额及比率必须有限且非负')
        name = info.field_name
        limits = {'initial_cash': D('1000000000000'), 'minimum_commission': D('100000'), 'slippage_bps': D('1000'), 'stop_loss': D('1'), 'commission_rate': D('0.1'), 'stamp_tax': D('0.1'), 'max_participation': D('0.1')}
        if number > limits[name] or (name in ('initial_cash', 'max_participation') and number == 0):
            raise ValueError('超出研究输入范围')
        if name in ('initial_cash', 'minimum_commission') and number != number.quantize(CENT):
            raise ValueError('人民币金额最多两位小数')
        return format(number, 'f')


def init_db(var_dir):
    with database(var_dir) as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS experiments(
          id TEXT PRIMARY KEY,name TEXT NOT NULL,dataset_id TEXT NOT NULL,strategy TEXT NOT NULL,
          status TEXT NOT NULL,config TEXT NOT NULL,manifest TEXT NOT NULL,manifest_hash TEXT NOT NULL,
          result TEXT,created_at TEXT NOT NULL,completed_at TEXT);
        CREATE TRIGGER IF NOT EXISTS experiment_config_immutable BEFORE UPDATE OF config,manifest,manifest_hash,dataset_id,strategy ON experiments
        BEGIN SELECT RAISE(ABORT,'experiment manifest is immutable'); END;
        CREATE TABLE IF NOT EXISTS experiment_runs(
          id TEXT PRIMARY KEY,experiment_id TEXT NOT NULL REFERENCES experiments(id),result_hash TEXT NOT NULL,
          result TEXT NOT NULL,created_at TEXT NOT NULL);
        ''')


def _decode(row, include_result=False):
    obj = dict(row)
    obj['config'] = json.loads(obj['config'])
    obj['manifest'] = json.loads(obj['manifest'])
    if include_result:
        obj['result'] = json.loads(obj['result']) if obj['result'] else None
    else:
        obj.pop('result', None)
    return obj


def _find(c, experiment_id):
    row = c.execute('SELECT * FROM experiments WHERE id=?', (experiment_id,)).fetchone()
    if row is None:
        fail('EXPERIMENT_NOT_FOUND', '实验不存在', 404)
    return row


def _source_identity():
    root = Path(__file__).resolve().parents[2]
    try:
        # Git otherwise walks into a containing, unrelated checkout for copied
        # deliveries. Inherited Git redirections must not supply another identity.
        git_environment = {key:value for key,value in os.environ.items() if not key.upper().startswith('GIT_')}
        checkout = subprocess.check_output(['git', '-C', str(root), 'rev-parse', '--show-toplevel'],
            stderr=subprocess.DEVNULL, timeout=2, env=git_environment).decode().strip()
        commit = (subprocess.check_output(['git', '-C', str(root), 'rev-parse', 'HEAD'],
            stderr=subprocess.DEVNULL, timeout=2, env=git_environment).decode().strip()
            if Path(checkout).resolve()==root else None)
    except Exception:
        commit = None
    lock = root / 'requirements.lock'
    lock_complete = lock.exists()
    if not lock_complete:
        lock = root / 'requirements.txt'
    modules = {name: hashlib.sha256((root / 'apps/api' / name).read_bytes()).hexdigest()
               for name in ('quant.py', 'data.py', 'core.py', 'research_config.py', 'experiment_comparison.py', 'historical_fees.py') if (root / 'apps/api' / name).exists()}
    environment = {'python': sys.version, 'packages': {name: version(name) for name in ('fastapi', 'pydantic', 'pyarrow')}}
    return {'code_commit': commit, 'code_sha256': digest(modules), 'code_modules': modules,
            'dependency_lock_sha256': hashlib.sha256(lock.read_bytes()).hexdigest() if lock.exists() else None,
            'dependency_lock_file': lock.name if lock.exists() else None, 'dependency_lock_complete': lock_complete,
            'environment': environment, 'environment_hash': digest(environment)}


@router.get('/experiments')
def list_experiments(request: Request):
    with db(request) as c:
        return {'items': [_decode(row) for row in c.execute('SELECT * FROM experiments ORDER BY created_at DESC LIMIT 500')]}


@router.post('/experiments', status_code=201)
def create_experiment(body: ExperimentInput, request: Request):
    return _create_experiment(body, request)


def _create_experiment(body: ExperimentInput, request: Request, *, lineage=None):
    from .data import get_dataset_manifest
    dataset = get_dataset_manifest(request.app.state.var_dir, body.dataset_id)
    from .research_config import get_version, PARAMETERS
    published=get_version(request.app.state.var_dir,body.configuration_version_id) if body.configuration_version_id else None
    if published:
        supplied=body.model_dump()
        if any(supplied[key]!=published['parsed'].get(key, ExperimentInput.model_fields[key].default) for key in PARAMETERS if key in body.model_fields_set):
            fail('CONFIG_INLINE_CONFLICT','选择发布版本后不能用不同的内联参数覆盖，请创建新配置版本',409)
        body=ExperimentInput.model_validate({'name':body.name,'dataset_id':body.dataset_id,**published['parsed'],'configuration_version_id':published['id']})
    config = body.model_dump(exclude={'configuration_version_id'})
    snapshot={'origin':'PUBLISHED_VERSION','version_id':published['id'],'version_sha256':published['sha256'],'raw_input':published['raw_input'],'effective_parameters':published['parsed'],'scope':'daily_research_only'} if published else {'origin':'LEGACY_INLINE_DEFAULTS','version_id':None,'effective_parameters':{key:config[key] for key in PARAMETERS},'scope':'daily_research_only'}
    identity = _source_identity()
    created = now()
    manifest = {
        'schema_version': 1, 'mode': 'historical_backtest', 'config': config, 'configuration_snapshot':snapshot,
        'dataset_id': body.dataset_id, 'data_hash': dataset.get('sha256') or dataset.get('manifest', {}).get('sha256'),
        'dataset_manifest': dataset, 'synthetic': bool(dataset.get('synthetic', False)),
        'question': '固定日线规则在登记成本与约束下的历史行为', 'hypothesis': '研究候选，不预设盈利结论',
        'controls': ['cash', 'same_universe_equal_weight'], 'market': 'CN_MAINBOARD', 'frequency': 'daily',
        'feature': {'version': 'trailing-close-return-v1', 'lookback': body.lookback, 'score_semantics': 'ranking'},
        'model': {'kind': 'deterministic_rule', 'fit': False, 'framework': 'project-native', 'qlib': 'NOT_INTEGRATED'},
        'labels': None, 'portfolio': {'version': 'top-n-equal-allocation-v1', 'top_n': body.top_n, 'tie_break': 'symbol ascending'},
        'exit_policy': {'version': 'close-risk-holding-ranking-v1', 'priority': ['stop_loss', 'holding_days', 'rank_drop']},
        'costs': {k: config[k] for k in ('commission_rate', 'minimum_commission', 'stamp_tax', 'slippage_bps')},
        'fill_model': {'version': 'next-open-daily-estimate-v1', 'decision_cutoff': '18:00 Asia/Shanghai', 'execution': 'next available session open plus adverse slippage', 'participation': config['max_participation'], 'volume_basis': 'full-day conservative cap; not proof of opening liquidity', 'buy_residual': 'cancel at day end', 'sell_residual': 're-evaluate and retry'},
        'rule_set_id': RULE_VERSION, 'calendar': dataset.get('manifest', {}).get('calendar_version', 'snapshot observed dates; not verified exchange calendar'),
        'reference_version_id': dataset.get('reference_version_id'), 'reference_provenance': dataset.get('reference_provenance'),
        'availability_policy': 'available_at <= 18:00 Asia/Shanghai; latest known revision per symbol/date',
        'time_split': {'train_ratio': body.train_ratio, 'purpose': 'descriptive chronological split; no supervised fitting or protected holdout claim'},
        'method_known_at': created, 'proposal_created_at': created, 'historical_research_grade': 'POST_HOC_RESEARCH',
        'llm_provider': None, 'random_seed': 0, 'evaluator_version': EVALUATOR_VERSION,
        'budget': {'max_rows': 200000, 'max_dates': 5000, 'external_cost': '0.00'}, **identity,
        'fully_reproducible': bool(identity['code_commit'] and identity['dependency_lock_sha256'] and identity['dependency_lock_complete']),
    }
    from .historical_fees import config_manifest
    manifest['fee_policy'] = config_manifest(config)
    if config['fee_model']=='cn_a_history_v1':manifest['costs']['stamp_tax']='DATE_VERSIONED_SEE_FEE_POLICY'
    if lineage is not None:
        manifest['reevaluation_lineage'] = lineage
    item_id = uid('exp')
    with db(request) as c:
        c.execute('INSERT INTO experiments VALUES(?,?,?,?,?,?,?,?,?,?,?)', (item_id, body.name, body.dataset_id, body.strategy, 'DRAFT', json.dumps(config), json.dumps(manifest, ensure_ascii=False), digest(manifest), None, created, None))
        return _decode(_find(c, item_id))


@router.get('/experiments/compare')
def compare_experiments(request: Request, ids: str = Query(min_length=1, max_length=2000)):
    chosen = list(dict.fromkeys(ids.split(',')))
    if not 2 <= len(chosen) <= 10:
        fail('COMPARISON_SIZE', '选择 2 至 10 个实验')
    from .experiment_comparison import compare
    with db(request) as c:
        return compare(c,request.app.state.var_dir,chosen)


from .experiment_comparison import ReevaluationInput


@router.get('/experiments/reevaluation-preview')
def reevaluation_preview(request: Request, baseline_id: str = Query(min_length=1,max_length=100), candidate_id: str = Query(min_length=1,max_length=100)):
    from .experiment_comparison import preview
    with db(request) as c:
        return preview(c,request,baseline_id,candidate_id)


@router.post('/experiments/reevaluations', status_code=201)
def reevaluations(body: ReevaluationInput, request: Request):
    from .experiment_comparison import create_pair
    return create_pair(body,request)


@router.get('/experiments/{experiment_id}')
def get_experiment(experiment_id: str, request: Request):
    with db(request) as c:
        result=_decode(_find(c, experiment_id))
    from .data_withdrawals import impact_overlay
    return impact_overlay(request.app.state.var_dir,result,[result['dataset_id']])


@router.post('/experiments/{experiment_id}/runs', status_code=202)
def run_experiment(experiment_id: str, request: Request):
    from .jobs import enqueue
    with db(request) as c:
        row=_find(c, experiment_id)
        from .data_withdrawals import assert_dataset_active
        assert_dataset_active(request.app.state.var_dir,row['dataset_id'])
    job = enqueue(request, 'backtest', {'experiment_id': experiment_id})
    return {**job, 'job_id': job['id'], 'experiment_id': experiment_id}


@router.get('/experiments/{experiment_id}/report')
def get_report(experiment_id: str, request: Request):
    with db(request) as c:
        experiment = _decode(_find(c, experiment_id), True)
    if experiment['result'] is None:
        fail('REPORT_NOT_READY', '回测尚未完成，请查看任务状态', 409)
    from .data_withdrawals import impact_overlay
    return impact_overlay(request.app.state.var_dir,experiment['result'],[experiment['dataset_id']])


def evaluate_curve(curve, initial_cash, trades, annualization_days=252):
    initial = D(initial_cash)
    returns, peaks, prev = [], initial, initial
    for point in curve:
        equity = D(point['equity'])
        ret = equity / prev - 1 if prev else D(0)
        peaks = max(peaks, equity)
        point.update(unit_nav=ratio(equity / initial), daily_return=ratio(ret), drawdown=ratio(1 - equity / peaks if peaks else 0))
        returns.append(float(ret))
        prev = equity
    final = prev
    total_return = final / initial - 1
    n = len(curve)
    vol = statistics.stdev(returns) * math.sqrt(annualization_days) if n > 1 else None
    annualized = None
    if n >= 20 and final > 0:
        try:
            annualized = math.expm1(math.log(float(final / initial)) * annualization_days / n)
        except OverflowError:
            pass
    avg_equity = sum((D(p['equity']) for p in curve), D(0)) / n if n else initial
    turnover = sum((D(t['notional']) for t in trades), D(0)) / (2 * avg_equity) if avg_equity else D(0)
    fees = sum((D(t['fee']) for t in trades), D(0))
    return {'initial_cash': money(initial), 'final_equity': money(final), 'total_return': ratio(total_return), 'max_drawdown': max((p['drawdown'] for p in curve), default='0.00000000'), 'annualized_return': ratio(annualized), 'annualized_volatility': ratio(vol), 'sharpe': ratio(statistics.mean(returns) * annualization_days / vol) if vol else None, 'turnover': ratio(turnover), 'total_fees': money(fees), 'trade_count': len(trades), 'win_rate': ratio(sum(x > 0 for x in returns) / n) if n else None, 'annualization_days': annualization_days, 'metric_definitions': {'win_rate': 'positive daily returns / all observed days', 'volatility': 'sample stdev daily returns * sqrt(annualization_days)', 'turnover': 'gross traded notional / (2 * mean daily equity)', 'drawdown': 'positive loss fraction of NAV including initial NAV=1', 'cash_flow': 'no external cash flows supported', 'annualized_return': 'suppressed below 20 observations'}}


def _timestamp(value):
    result = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    if result.tzinfo is None:
        raise ValueError('数据时间戳必须带时区')
    return result


def simulate(rows, config, synthetic=True, session_dates=None, *, fee_policy=None):
    """Pure simulator: decisions only inspect available revisions; next-bar execution is explicit."""
    if fee_policy is None:
        from .historical_fees import from_config
        fee_policy = from_config(config)
    if len(rows) > 200000:
        raise ValueError('数据行数超出单任务预算')
    if any(r.get('company_action', 'NONE') not in ('NONE', None) for r in rows):
        raise ValueError('COMPANY_ACTION_UNSUPPORTED: 公司行为账务尚未实现，相关实验不能运行')
    if any(r.get('price_type', 'raw') != 'raw' for r in rows):
        raise ValueError('PRICE_BASIS: 撮合与估值仅接受原始价格')
    rows = sorted(rows, key=lambda r: (r['date'], r['symbol'], _timestamp(r['available_at']), r.get('revision', 0)))
    if not rows:
        raise ValueError('数据快照为空')
    observed_dates=sorted({r['date'] for r in rows})
    dates = session_dates if session_dates is not None else observed_dates
    if dates!=sorted(set(dates)) or not set(observed_dates).issubset(dates):
        raise ValueError('SESSION_AXIS_INVALID: 隔离快照交易日轴缺失或不一致')
    if len(dates) > 5000:
        raise ValueError('交易日数超出单任务预算')
    if fee_policy is not None:
        fee_symbols = {r['symbol'] for r in rows}
        for day in dates:
            for symbol in fee_symbols:fee_policy.validate(day, symbol)
    originals = {}
    for r in rows:
        originals.setdefault((r['date'], r['symbol']), r)
    arrivals = sorted(rows, key=lambda r: (_timestamp(r['available_at']), r['date'], r['symbol'], r.get('revision', 0)))
    arrival_index = 0
    known = defaultdict(dict)
    cash, positions, pending, prices = D(config['initial_cash']), {}, {}, {}
    trades, blocked, curve, predictions, targets = [], [], [], [], []
    commission_rate, minimum, stamp = (D(config[k]) for k in ('commission_rate', 'minimum_commission', 'stamp_tax'))
    slip = D(config['slippage_bps']) / 10000
    participation = D(config.get('max_participation', '0.01'))
    for day_index, day in enumerate(dates):
        # Submitted after preceding close. Sells execute before buys; never same-day signal execution.
        new_pending = {}
        for symbol, intent in sorted(pending.items(), key=lambda kv: (kv[1]['side'] == 'BUY', kv[0])):
            side = intent['side']
            bar = originals.get((day, symbol))
            reason = None
            if bar is None:
                reason = 'MISSING_BAR'
            elif bar.get('trade_status', 'NORMAL') not in (('NORMAL', 'TRADING', 'ACTIVE', 'RISK_WARNING') if side == 'SELL' else ('NORMAL', 'TRADING', 'ACTIVE')) or int(bar['volume']) == 0:
                reason = 'SUSPENDED_OR_NO_VOLUME'
            elif side == 'BUY' and bar.get('risk_warning', False):
                reason = 'RISK_WARNING'
            elif not synthetic and (not bar.get('limit_up_price') or not bar.get('limit_down_price')):
                reason = 'UNVERIFIED_PRICE_LIMIT_RULES'
            if bar is not None and reason is None:
                price = (D(bar['open']) * (1 + slip if side == 'BUY' else 1 - slip)).quantize(CENT, rounding=ROUND_HALF_UP)
                bound = bar.get('limit_up_price' if side == 'BUY' else 'limit_down_price')
                if bound and (price >= D(bound) if side == 'BUY' else price <= D(bound)):
                    reason = 'LIMIT_UP' if side == 'BUY' else 'LIMIT_DOWN'
                if price <= 0:
                    reason = 'INVALID_EXECUTION_PRICE'
            if reason:
                blocked.append({'date': day, 'symbol': symbol, 'side': side, 'reason': reason, 'requested_quantity': intent['quantity'], 'decision_date': intent['decision_date']})
                if side == 'SELL':
                    new_pending[symbol] = intent
                continue
            cap = int((D(bar['volume']) * participation / 100).to_integral_value(rounding=ROUND_DOWN)) * 100
            quantity = min(intent['quantity'], cap)
            if side == 'SELL':
                held = positions.get(symbol)
                quantity = min(quantity, held['quantity'] if held and held['entry_date'] < day else 0)
            if side == 'BUY':
                affordable = min((cash - minimum) / price, cash / (price * (1 + commission_rate)))
                quantity = min(quantity, max(0, int((affordable / 100).to_integral_value(rounding=ROUND_DOWN)) * 100))
                while quantity > 0:
                    notional = price * quantity
                    fee = max(minimum, notional * commission_rate).quantize(CENT, rounding=ROUND_HALF_UP)
                    if fee_policy is not None:
                        _, transfer_charge, _ = fee_policy.quote(day, symbol, 'BUY', notional, fee)
                        fee += transfer_charge
                    if notional + fee <= cash:
                        break
                    quantity -= 100
            if quantity <= 0:
                blocked.append({'date': day, 'symbol': symbol, 'side': side, 'reason': 'VOLUME_CASH_OR_T1', 'requested_quantity': intent['quantity'], 'decision_date': intent['decision_date']})
                if side == 'SELL':
                    new_pending[symbol] = intent
                continue
            notional = (price * quantity).quantize(CENT)
            commission = max(minimum, notional * commission_rate).quantize(CENT, rounding=ROUND_HALF_UP)
            tax = (notional * stamp).quantize(CENT, rounding=ROUND_HALF_UP) if side == 'SELL' else D(0)
            fee_details = {}
            transfer_charge = D(0)
            if fee_policy is not None:
                tax, transfer_charge, fee_details = fee_policy.quote(day, symbol, side, notional, commission)
            fee = commission + tax + transfer_charge
            if side == 'SELL' and cash + notional < fee:
                blocked.append({'date': day, 'symbol': symbol, 'side': side,
                                'reason': 'INSUFFICIENT_CASH_FOR_SELL_COST',
                                'requested_quantity': intent['quantity'], 'decision_date': intent['decision_date']})
                new_pending[symbol] = intent
                continue
            if side == 'BUY':
                cash -= notional + fee
                positions[symbol] = {'quantity': quantity, 'entry_date': day, 'entry_index': day_index, 'cost': (notional + fee) / quantity}
            else:
                cash += notional - fee
                positions[symbol]['quantity'] -= quantity
                if positions[symbol]['quantity'] == 0:
                    del positions[symbol]
                if quantity < intent['quantity']:
                    new_pending[symbol] = {**intent, 'quantity': intent['quantity'] - quantity}
            trades.append({'date': day, 'decision_date': intent['decision_date'], 'symbol': symbol, 'side': side, 'quantity': quantity, 'price': money(price), 'notional': money(notional), 'commission': money(commission), 'stamp_tax': money(tax), 'fee': money(fee), 'cash_after': money(cash), 'reason': intent['reason'], **fee_details})
            if quantity < intent['quantity']:
                blocked.append({'date': day, 'symbol': symbol, 'side': side, 'reason': 'PARTIAL_FILL_RESIDUAL', 'requested_quantity': intent['quantity'], 'filled_quantity': quantity})
        pending = new_pending
        cutoff = datetime.combine(datetime.fromisoformat(day).date(), time(18), SHANGHAI)
        while arrival_index < len(arrivals) and _timestamp(arrivals[arrival_index]['available_at']) <= cutoff:
            row = arrivals[arrival_index]
            if row['date'] <= day:
                known[row['symbol']][row['date']] = row
            arrival_index += 1
        scores = []
        stale = []
        for symbol, history in sorted(known.items()):
            available = [history[d] for d in sorted(history) if d <= day]
            if not available:
                continue
            current = available[-1]
            prices[symbol] = D(current['close'])
            if current['date'] != day:
                if symbol in positions:
                    stale.append(symbol)
                continue
            if current.get('trade_status', 'NORMAL') not in ('NORMAL', 'TRADING', 'ACTIVE') or int(current['volume']) <= 0 or current.get('risk_warning', False):
                continue
            if config['strategy'] == 'momentum':
                if len(available) <= config['lookback']:
                    continue
                if session_dates is not None:
                    required_dates=dates[max(0,day_index-config['lookback']):day_index+1]
                    if len(required_dates)!=config['lookback']+1 or any(d not in history for d in required_dates):
                        blocked.append({'date':day,'symbol':symbol,'reason':'QUARANTINED_OR_MISSING_FEATURE_WINDOW','side':'SIGNAL'})
                        continue
                    previous=history[required_dates[0]]
                else:previous=available[-1-config['lookback']]
                score = D(current['close']) / D(previous['close']) - 1
            else:
                score = D(0)
            scores.append((symbol, score))
        # Entry-price fallback is retained for unvalued holdings; never erase a held security.
        market_value = sum((D(p['quantity']) * prices.get(s, p['cost']) for s, p in positions.items()), D(0))
        equity = cash + market_value
        curve.append({'date': day, 'equity': money(equity), 'cash': money(cash), 'market_value': money(market_value), 'stale_valuations': stale, 'positions': [{'symbol': s, 'quantity': p['quantity'], 'mark_price': money(prices.get(s, p['cost']))} for s, p in sorted(positions.items())]})
        ranked = sorted(scores, key=lambda x: (-x[1], x[0]))[:config['top_n']]
        if config['strategy'] == 'cash':
            ranked = []
        selected = {s for s, _ in ranked}
        predictions.extend({'date': day, 'symbol': s, 'score': ratio(score), 'semantics': 'ranking'} for s, score in ranked)
        for symbol, p in sorted(positions.items()):
            reasons = []
            if prices.get(symbol, p['cost']) / p['cost'] - 1 <= -D(config['stop_loss']) and D(config['stop_loss']) > 0:
                reasons.append('stop_loss')
            if day_index - p['entry_index'] + 1 >= config['holding_days']:
                reasons.append('holding_days')
            if ranked and symbol not in selected:
                reasons.append('rank_drop')
            if reasons:
                pending[symbol] = {'side': 'SELL', 'quantity': p['quantity'], 'decision_date': day, 'reason': ','.join(reasons)}
        if ranked:
            allocation = equity / len(ranked)
            available_budget = cash
            for symbol, _ in ranked:
                if symbol in positions or symbol in pending:
                    continue
                budget = min(allocation, available_budget)
                price = prices[symbol]
                quantity = max(0, int(((budget - minimum) / (price * (1 + commission_rate + slip)) / 100).to_integral_value(rounding=ROUND_DOWN)) * 100)
                if quantity:
                    pending[symbol] = {'side': 'BUY', 'quantity': quantity, 'decision_date': day, 'reason': 'rank_entry' if config['strategy'] == 'momentum' else 'equal_weight_entry'}
                    available_budget -= price * quantity + max(minimum, price * quantity * commission_rate)
            targets.append({'date': day, 'symbols': sorted(selected), 'target_weight': ratio(D(1)/len(ranked)), 'intents': [{'symbol': s, **v} for s, v in sorted(pending.items())]})
    metrics = evaluate_curve(curve, config['initial_cash'], trades, config.get('annualization_days', 252))
    return {'metrics': metrics, 'equity_curve': curve, 'trades': trades, 'blocked_events': blocked, 'predictions': predictions, 'target_portfolios': targets, 'pending_intents': [{'symbol': s, **v} for s, v in sorted(pending.items())]}


def execute_backtest(payload, var_dir):
    from .data import load_rows, get_dataset_manifest
    path = Path(var_dir) / 'business.sqlite'
    conn = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    conn.row_factory = sqlite3.Row
    try:
        exp = _decode(_find(conn, payload['experiment_id']))
    finally:
        conn.close()
    current_identity = _source_identity()
    for key in ('code_sha256', 'dependency_lock_sha256', 'environment_hash'):
        if current_identity[key] != exp['manifest'][key]:
            raise ValueError('EXPERIMENT_ENVIRONMENT_CHANGED: 代码或依赖已经改变，请创建新实验版本')
    metadata = get_dataset_manifest(var_dir, exp['dataset_id'])
    rows = load_rows(var_dir, exp['dataset_id'], include_revisions=True)
    if metadata.get('sha256') != exp['manifest']['data_hash']:
        raise ValueError('DATA_HASH_CHANGED: 数据快照与登记清单不一致')
    from .historical_fees import config_manifest
    if exp['config'].get('fee_model')=='cn_a_history_v1' and exp['manifest'].get('fee_policy')!=config_manifest(exp['config']):
        raise ValueError('FEE_POLICY_CHANGED')
    synthetic = exp['manifest']['synthetic']
    session_dates=metadata.get('session_dates')
    result = simulate(rows, exp['config'], synthetic,session_dates)
    cash_config = {**exp['config'], 'strategy': 'cash'}
    cash_result = simulate(rows, cash_config, synthetic,session_dates)
    equal_result = result if exp['config']['strategy'] == 'equal_weight' else simulate(rows, {**exp['config'], 'strategy': 'equal_weight'}, synthetic,session_dates)
    split = max(1, min(len(result['equity_curve'])-1, int(len(result['equity_curve']) * exp['config']['train_ratio'])))
    curve = result['equity_curve']
    warnings = ['历史回测为事后研究，不构成收益保证或实盘准入', '日线开盘加滑点与全天成交量上限均为估计，不能证明开盘实际可成交', '未实现过户/经手费细分、日期版本费率及已校准市场冲击；费用为登记简化假设', '基准总收益数据未接入；仅展示现金和同股票池等权对照', '训练/测试区间仅作描述性时间切分，不是隔离保留集', '当前模型为确定性规则；未实现 Qlib、LightGBM 或监督训练']
    if exp['config'].get('fee_model')=='cn_a_history_v1':
        warnings[2]='印花税/过户费按冻结版本和成交日计算；佣金为用户假设，过户费按声明另收或已含；逐笔取整与最低佣金未核验券商委托归并规则'
    if synthetic:
        warnings.insert(0, '合成数据演示，不能用于市场有效性判断')
    if not exp['manifest']['fully_reproducible']:
        warnings.append('缺少代码提交或锁文件标识，尚未满足完整环境复现门槛')
    result.update(experiment_id=exp['id'], mode='historical_backtest', status='COMPLETED', synthetic=synthetic, research_conclusion='INCONCLUSIVE', manifest=exp['manifest'], manifest_hash=exp['manifest_hash'], data_hash=exp['manifest']['data_hash'], evaluator_version=EVALUATOR_VERSION, warnings=warnings,
        cash_baseline={'metrics': cash_result['metrics'], 'equity_curve': cash_result['equity_curve']}, equal_weight_baseline={'metrics': equal_result['metrics'], 'equity_curve': equal_result['equity_curve']},
        chronological_split={'training_end': curve[split-1]['date'], 'evaluation_start': curve[split]['date'] if split < len(curve) else None, 'fit_performed': False, 'protected_holdout': False},
        benchmark={'status': 'NOT_CONFIGURED', 'total_return_series': None})
    result['result_hash'] = digest(result)
    return result


def publish_backtest(payload, result, var_dir):
    with database(var_dir) as c:
        exp = _find(c, payload['experiment_id'])
        from .data_withdrawals import assert_dataset_active
        assert_dataset_active(var_dir,exp['dataset_id'])
        if result.get('manifest_hash') != exp['manifest_hash'] or result.get('experiment_id') != exp['id']:
            raise ValueError('回测结果与实验清单不匹配')
        claimed = result.get('result_hash')
        actual = digest({k: v for k, v in result.items() if k != 'result_hash'})
        if claimed != actual:
            raise ValueError('回测结果校验失败')
        previous = json.loads(exp['result']) if exp['result'] else None
        if previous and previous['result_hash'] != claimed:
            raise ValueError('相同不可变实验产生不同结果，禁止覆盖；请登记新版本')
        if previous:
            return previous
        published = {**result, 'run_id': uid('run'), 'generated_at': now()}
        c.execute('INSERT INTO experiment_runs VALUES(?,?,?,?,?)', (published['run_id'], exp['id'], claimed, json.dumps(published, ensure_ascii=False), published['generated_at']))
        c.execute('UPDATE experiments SET status=?,result=?,completed_at=? WHERE id=?', ('COMPLETED', json.dumps(published, ensure_ascii=False), published['generated_at'], exp['id']))
        return published
