"""Bounded, deterministic model research. No generated code or pickle is executed."""
from __future__ import annotations

from collections import Counter
import hashlib
import json
import math
import os
import platform
import sqlite3
import time
from datetime import datetime, time as day_time
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

import numpy as np
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator, model_serializer

from .core import database, db, digest, now, uid
from .admission import coordinated_mutation
from . import prediction_protocol as pp
from .data import get_dataset_manifest, load_rows
from .artifact_publication import owner_reference, pending_guard, pending_value
from .artifact_publication import register_owner, stage_file, bind_after_commit, verify_publication, verify_registered_path

router = APIRouter()
VERSION = "daily-ridge-v1"
MAX_ROWS = 20_000
MAX_SECONDS = 30
ALPHAS = (0.000001, 0.0001, 0.01, 0.1, 1.0, 10.0, 100.0, 1000.0)
SHANGHAI = ZoneInfo("Asia/Shanghai")
Factor = Literal["momentum", "volatility", "volume_ratio", "intraday_return", "range_ratio"]
FACTOR_REGISTRY = {
    "momentum": {"name": "过去窗口动量", "formula": "close(t)/close(t-lookback)-1", "fields": ["close"], "window": "lookback+1"},
    "volatility": {"name": "过去窗口波动率", "formula": "std(log(close[j]/close[j-1]), ddof=0)", "fields": ["close"], "window": "lookback+1"},
    "volume_ratio": {"name": "成交量相对历史均值", "formula": "volume(t)/mean(volume[t-lookback:t])-1", "fields": ["volume"], "window": "lookback+1"},
    "intraday_return": {"name": "当日开收盘变化", "formula": "close(t)/open(t)-1", "fields": ["open", "close"], "window": "1"},
    "range_ratio": {"name": "当日振幅", "formula": "(high(t)-low(t))/close(t)", "fields": ["high", "low", "close"], "window": "1"},
}


def fail(code, message, status=422):
    raise HTTPException(status, {"code": code, "message": message})


def _publication_owner(var_dir, record):
    path = Path(var_dir).resolve() / 'business.sqlite'
    with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as conn:
        row = conn.execute('SELECT metadata FROM model_experiments WHERE id=?', (record['owner_id'],)).fetchone()
        if not row: return 'ORPHAN'
        metadata = json.loads(row[0])
        job = conn.execute('SELECT status,lease_until FROM jobs WHERE id=?', (record['task_id'],)).fetchone()
    ref = owner_reference(metadata)
    if metadata.get('status') == 'COMPLETED' and ref.get('publication_id') == record['id'] and job and job[0] == 'SUCCEEDED':
        return 'COMMITTED'
    from .queue_clock import job_owner_state
    return job_owner_state(var_dir,record['task_id'])


register_owner('model', _publication_owner)


def init_db(var_dir):
    with database(var_dir) as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS model_experiments (
          id TEXT PRIMARY KEY, created_at TEXT NOT NULL, status TEXT NOT NULL,
          config_hash TEXT NOT NULL, metadata TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS model_holdout_access (
          id TEXT PRIMARY KEY, experiment_id TEXT NOT NULL, dataset_id TEXT NOT NULL,
          content_sha256 TEXT NOT NULL, start_date TEXT NOT NULL, end_date TEXT NOT NULL,
          accessed_at TEXT NOT NULL, selected_alpha REAL NOT NULL, purpose TEXT NOT NULL);
        """)


class ModelExperiment(pp.ProtocolInput):
    model_config = ConfigDict(extra="forbid")
    framework: Literal['native_ridge', 'qlib'] = 'native_ridge'
    qlib_session_dates: list[str] | None = Field(default=None, min_length=1, max_length=200)
    name: str = Field(default="价量岭回归研究", min_length=1, max_length=120)
    dataset_id: str = Field(pattern=r"^ds_[0-9a-f]{24}$")
    research_view_id: str | None = Field(default=None, max_length=100)
    configuration_version_id: str | None = Field(default=None, max_length=100)
    feature_set_version_id: str | None = Field(default=None, min_length=1, max_length=100)
    max_rows: int = Field(default=20000, ge=1, le=20000, strict=True)
    max_seconds: int = Field(default=30, ge=1, le=30, strict=True)
    factors: list[Factor] = Field(default_factory=lambda: ["momentum", "volatility", "volume_ratio"], min_length=1, max_length=5)
    lookback: int = Field(default=5, ge=2, le=20, strict=True)
    horizon: int = Field(default=1, ge=1, le=10, strict=True)
    candidate_alphas: list[float] = Field(default_factory=lambda: [0.1, 1.0, 10.0], min_length=1, max_length=8)

    @model_validator(mode='after')
    def feature_set_contract(self):
        if self.framework == 'qlib':
            if (self.qlib_session_dates is None or self.qlib_session_dates != sorted(set(self.qlib_session_dates))
                    or any(datetime.strptime(d, '%Y-%m-%d').strftime('%Y-%m-%d') != d for d in self.qlib_session_dates)):
                raise ValueError('QLIB_EXPLICIT_SESSION_AXIS_REQUIRED: freeze ordered synthetic session dates; never infer missing days from quote rows')
            if (self.research_view_id is not None or self.feature_set_version_id is not None
                    or self.configuration_version_id is not None or self.prediction_protocol is not None
                    or self.factors != ['momentum', 'volatility', 'volume_ratio'] or self.lookback != 5
                    or self.horizon != 1 or self.candidate_alphas != [0.1, 1.0, 10.0]
                    or self.max_rows > 2000 or self.max_seconds != 30):
                raise ValueError('QLIB_FIRST_STAGE_CONTRACT: fixed 3 factors/lookback=5/horizon=1/alphas=[0.1,1,10], max_rows<=2000, max_seconds=30; no view/FeatureSet/published-config/diagnostic-protocol yet')
        elif self.qlib_session_dates is not None:
            raise ValueError('QLIB_SESSION_AXIS_FRAMEWORK_MISMATCH')
        if self.feature_set_version_id is not None:
            if self.model_fields_set & {'factors', 'lookback', 'configuration_version_id', 'research_view_id'}:
                raise ValueError('FEATURE_SET_INLINE_CONFLICT: FeatureSet cannot combine with explicit legacy factors, lookback, published configuration or research view')
        return self

    @model_serializer(mode='wrap')
    def legacy_serialization(self, handler):
        result = handler(self)
        if self.framework == 'native_ridge': result.pop('framework', None)
        if self.qlib_session_dates is None: result.pop('qlib_session_dates', None)
        if self.prediction_protocol is None: result.pop('prediction_protocol', None)
        if self.feature_set_version_id is None: result.pop('feature_set_version_id', None)
        else:
            for key in ('factors', 'lookback', 'configuration_version_id', 'research_view_id'): result.pop(key, None)
        return result

    @field_validator("factors")
    @classmethod
    def unique_factors(cls, value):
        if len(set(value)) != len(value):
            raise ValueError("特征列不能重复")
        return value

    @field_validator("candidate_alphas", mode="before")
    @classmethod
    def allowed_alphas(cls, value):
        if not isinstance(value, list) or any(type(a) not in (int, float) or not math.isfinite(a) or a not in ALPHAS for a in value):
            raise ValueError("alpha 只能从已登记的有限候选网格中选择")
        if len(set(value)) != len(value):
            raise ValueError("候选参数不能重复")
        return sorted(value)


class PredictionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_id: str = Field(pattern=r"^ds_[0-9a-f]{24}$")
    research_view_id: str | None = Field(default=None, max_length=100)
    as_of: datetime | None = None

    @field_validator("as_of")
    @classmethod
    def aware_cutoff(cls, value):
        if value and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("预测时点必须包含时区")
        return value


def _deadline(deadline):
    if deadline is not None and time.monotonic() > deadline:
        fail("MODEL_BUDGET_EXCEEDED", "模型研究超过冻结的墙钟资源上限，未发布模型", 409)


def _research_view(var_dir,identifier,dataset_id,allow_withdrawn=False):
    from .research_views import load_view_context
    return load_view_context(var_dir,identifier,dataset_id,allow_withdrawn=allow_withdrawn)

def _training_view(var_dir,result,allow_withdrawn=False):
    identifier=result['config'].get('research_view_id')
    if not identifier:
        if result.get('research_view_snapshot'):fail('MODEL_RESEARCH_VIEW_INTEGRITY','原价模型不能混入调整视图',409)
        return None
    view=_research_view(var_dir,identifier,result['config']['dataset_id'],allow_withdrawn)
    if view['snapshot']!=result.get('research_view_snapshot'):fail('MODEL_RESEARCH_VIEW_INTEGRITY','训练研究视图身份不一致',409)
    return view

def _feature_snapshot(var_dir, result, allow_withdrawn=False):
    identifier=result['config'].get('feature_set_version_id')
    snapshot=result.get('feature_set_snapshot')
    if not identifier:
        if snapshot is not None: fail('MODEL_FEATURE_SET_INTEGRITY','Legacy model cannot contain FeatureSet',409)
        return None
    from .feature_sets import load_snapshot, validate_snapshot
    validate_snapshot(snapshot)
    if snapshot['version_id'] != identifier or load_snapshot(var_dir,identifier,allow_withdrawn=allow_withdrawn)!=snapshot:
        fail('MODEL_FEATURE_SET_INTEGRITY','FeatureSet differs from frozen definition',409)
    return snapshot


def _model_identity(snapshot=None, framework='native_ridge'):
    # Preserve zero-argument identity providers for all historical model paths.
    identity=_source_identity()
    if framework == 'qlib':
        from .qlib_research import managed_identity
        identity = {**identity, 'qlib': managed_identity()}
    return {**identity,'feature_set_implementation':snapshot['implementation_identity']} if snapshot else identity


def _implementation(config):
    if config.get('framework') == 'qlib':
        from .qlib_research import MANAGED_VERSION
        return MANAGED_VERSION
    return VERSION


def _validate_artifact_format(obj):
    if not isinstance(obj, dict): fail('MODEL_ARTIFACT_VERSION', '模型产物必须为登记的 JSON 对象', 409)
    if obj.get('model_type') == 'qlib_ridge':
        from .qlib_research import validate_artifact
        try: validate_artifact(obj)
        except ImportError: fail('QLIB_DEPENDENCIES_UNAVAILABLE', '已锁定的 Qlib 运行依赖不可用，模型保持阻断', 503)
        except (ValueError, KeyError, TypeError, OverflowError):
            fail('QLIB_ARTIFACT_CONTRACT', 'Qlib 产物状态、数值或运行环境不一致，禁止推理', 409)
    elif obj.get('implementation_version') != VERSION or obj.get('model_type') != 'ridge':
        fail('MODEL_ARTIFACT_VERSION', '模型格式未登记，禁止推理', 409)


def _feature_order(config, snapshot=None):
    return snapshot['columns'] if snapshot else config.factors


def _effective_parameters(config):
    from .model_config import PARAMETERS
    values=config.model_dump(mode='json')
    return {key:values[key] for key in PARAMETERS if key in values}


def _feature_schema(config, snapshot=None):
    if snapshot: return snapshot['schema_hash']
    return digest({'factors':config.factors,'method':'CAUSAL_TOTAL_RETURN_V1','volume':'CURRENT_SHARE_UNITS','intraday':'RAW'}) if config.research_view_id else digest(config.factors)

ADJUSTED_FACTOR_REGISTRY={key:dict(value) for key,value in FACTOR_REGISTRY.items()}
ADJUSTED_FACTOR_REGISTRY['momentum']['formula']='causal_total_return_chain(t)/chain(start)-1'
ADJUSTED_FACTOR_REGISTRY['volatility']['formula']='std(log(causal_total_return_steps), ddof=0)'
ADJUSTED_FACTOR_REGISTRY['volume_ratio']['formula']='current_share_units_volume(t)/mean(current_share_units_volume[window[:-1]])-1'

def _validated_rows(var_dir, dataset_id, as_of=None, max_rows=MAX_ROWS, adjusted=False):
    metadata = get_dataset_manifest(var_dir, dataset_id)
    if metadata["row_count"] > max_rows:
        fail("MODEL_ROW_BUDGET", "本地同步研究最多允许 20,000 行，需缩小快照")
    rows = load_rows(var_dir, dataset_id, as_of=as_of, include_revisions=True)
    if metadata.get("contains_revisions"):
        fail("MODEL_REVISIONS_UNSUPPORTED", "当前模型适配器尚未支持历史更正回放，请提供无更正版本的时点快照", 409)
    if not adjusted and any(row.get("company_action", "NONE") != "NONE" for row in rows):
        fail("MODEL_CORPORATE_ACTION_UNSUPPORTED", "公司行为未经适配校验，禁止用原始价格继续模型研究", 409)
    return rows, metadata


def feature_rows(rows, config, deadline=None, session_dates=None, adjustment_context=None, decision_cutoff=None, feature_set_snapshot=None):
    """Features use only same-day available, contiguous snapshot sessions.

    Revisions are rejected by the loader. Late daily bars are omitted, never
    backfilled into their earlier session. Every required bar must be known at
    that session's end; window gaps produce missing features.
    """
    if getattr(config, 'feature_set_version_id', None):
        if adjustment_context is not None:
            fail('MODEL_FEATURE_SET_RAW_ONLY','FeatureSet requires RAW prices; adjustment context is unsupported',409)
        return feature_set_rows(rows, config, feature_set_snapshot, deadline, session_dates, decision_cutoff)
    if feature_set_snapshot is not None: fail('MODEL_FEATURE_SET_INTEGRITY','Unexpected FeatureSet',409)
    dates = list(session_dates) if session_dates is not None else sorted({row["date"] for row in rows})
    known_dates=set(dates)
    if dates != sorted(known_dates) or any(row['date'] not in known_dates for row in rows):
        fail('MODEL_SESSION_AXIS','输入行与冻结交易日轴不一致，禁止压缩缺失日期',409)
    date_index = {d: index for index, d in enumerate(dates)}
    observed = {}
    excluded = {"late_or_unavailable": 0, "nontrading": 0, "window_missing": 0, "zero_volume_window": 0}
    for row in rows:
        _deadline(deadline)
        if row.get("trade_status", "TRADING") != "TRADING":
            excluded["nontrading"] += 1
            continue
        cutoff = datetime.combine(datetime.fromisoformat(row["date"]).date(), day_time.max, SHANGHAI)
        if datetime.fromisoformat(row["available_at"]) > cutoff:
            excluded["late_or_unavailable"] += 1
            continue
        key = (row["symbol"], row["date"])
        if key in observed:
            fail("MODEL_DUPLICATE_SESSION", "同一证券同一交易日不能有多个输入版本")
        observed[key] = row
    records = []
    lookback = config.lookback
    for (symbol, date), current in sorted(observed.items(), key=lambda item: (item[0][1], item[0][0])):
        index = date_index[date]
        if index < lookback:
            excluded["window_missing"] += 1
            continue
        window = [observed.get((symbol, dates[i])) for i in range(index - lookback, index + 1)]
        if any(row is None for row in window):
            excluded["window_missing"] += 1
            continue
        adjustment=None
        sample_cutoff=datetime.combine(datetime.fromisoformat(date).date(), day_time.max, SHANGHAI)
        if decision_cutoff is not None:sample_cutoff=min(sample_cutoff,decision_cutoff)
        if adjustment_context is not None:
            from .research_adjustments import adjusted_window
            adjustment=adjusted_window(window,adjustment_context,{},decision_time=sample_cutoff,session_dates=dates)
        closes = np.array([float(v) for v in adjustment['research_closes']] if adjustment else [float(row['close']) for row in window], dtype=np.float64)
        volumes=[float(v) for v in adjustment['volumes_current_share_units']] if adjustment else [float(row['volume']) for row in window]
        previous_volume = np.array(volumes[:-1])
        mean_volume = float(previous_volume.mean())
        if "volume_ratio" in config.factors and mean_volume == 0:
            excluded["zero_volume_window"] += 1
            continue
        values = {
            "momentum": float(closes[-1] / closes[0] - 1),
            "volatility": float(np.std(np.diff(np.log(closes)), ddof=0)),
            "volume_ratio": volumes[-1] / mean_volume - 1 if mean_volume > 0 else 0,
            "intraday_return": float(current["close"]) / float(current["open"]) - 1,
            "range_ratio": (float(current["high"]) - float(current["low"])) / float(current["close"]),
        }
        x = [values[name] for name in config.factors]
        if not all(math.isfinite(value) for value in x):
            fail("MODEL_NONFINITE_FEATURE", "价量因子存在非有限值，禁止拟合")
        records.append({"symbol": symbol, "instrument_id": current.get("instrument_id", symbol), "date": date, "date_index": index, "x": x,
                        "feature_available_at": max(row["available_at"] for row in window),
                        "decision_time": datetime.combine(datetime.fromisoformat(date).date(), day_time.max, SHANGHAI).isoformat()})
        if adjustment:
            records[-1]['research_adjustment']=adjustment
            records[-1]['feature_available_at']=adjustment['available_at']
            records[-1]['decision_time']=sample_cutoff.isoformat()
    return records, dates, observed, excluded


def feature_set_rows(rows, config, snapshot, deadline=None, session_dates=None, decision_cutoff=None):
    from .feature_sets import validate_snapshot, evaluate_feature_set, check_budget
    validate_snapshot(snapshot)
    check_budget(snapshot,len(rows))
    if snapshot['version_id']!=config.feature_set_version_id or config.research_view_id:
        fail('MODEL_FEATURE_SET_INTEGRITY','FeatureSet binding mismatch',409)
    if any(r.get('company_action','NONE')!='NONE' for r in rows): fail('MODEL_CORPORATE_ACTION_UNSUPPORTED','RAW FeatureSet does not support company actions',409)
    dates=list(session_dates) if session_dates is not None else sorted({r['date'] for r in rows})
    known_dates=set(dates)
    if dates!=sorted(known_dates) or any(r['date'] not in known_dates for r in rows): fail('MODEL_SESSION_AXIS','Invalid session axis',409)
    observed={}; excluded={'late_or_unavailable':0,'nontrading':0,'window_missing':0,'expression_missing':0}
    for row in rows:
        _deadline(deadline)
        key=(row['symbol'],row['date'])
        if key in observed: fail('MODEL_DUPLICATE_SESSION','Duplicate session',409)
        observed[key]=row
    available={}
    for key,row in observed.items():
        if row.get('trade_status','TRADING')!='TRADING': excluded['nontrading']+=1; continue
        cutoff=datetime.combine(datetime.fromisoformat(row['date']).date(),day_time.max,SHANGHAI)
        if datetime.fromisoformat(row['available_at'])>cutoff: excluded['late_or_unavailable']+=1; continue
        available[key]=row
    records=[]; positions={d:i for i,d in enumerate(dates)}
    for (symbol,date),row in sorted(available.items(),key=lambda item:(item[0][1],item[0][0])):
        _deadline(deadline); index=positions[date]
        if index<snapshot['lookback']: excluded['window_missing']+=1; continue
        window=[available.get((symbol,dates[i])) for i in range(index-snapshot['lookback'],index+1)]
        cutoff=datetime.combine(datetime.fromisoformat(date).date(),day_time.max,SHANGHAI)
        if decision_cutoff is not None: cutoff=min(cutoff,decision_cutoff)
        value=evaluate_feature_set(snapshot,window,cutoff,check=lambda:_deadline(deadline))
        if value.get('missing_reason'): excluded['expression_missing']+=1; continue
        records.append({'symbol':symbol,'instrument_id':row.get('instrument_id',symbol),'date':date,'date_index':index,
            'x':value['x'],'feature_available_at':value['feature_available_at'],'decision_time':cutoff.isoformat(),
            'feature_dependencies':value['dependencies']})
    return records,dates,available,excluded


def labelled_splits(records, dates, observed, config, adjustment_context=None, *, audit=None):
    """Separate label builder: future open prices are never feature inputs."""
    audit = [] if audit is None else audit
    audit_start = len(audit)
    n = len(dates)
    train_end, validation_end = int(n * .6), int(n * .8)
    gap = config.horizon + 1
    bounds = {"train": (0, train_end), "validation": (train_end + gap, validation_end), "test": (validation_end + gap, n)}
    splits = {name: [] for name in bounds}
    for sample in records:
        index = sample["date_index"]
        for name, (start, end) in bounds.items():
            label_end_index = index + gap
            if not start <= index < end:
                continue
            event={'symbol':sample['symbol'],'date':sample['date'],'partition':name,'status':'EXCLUDED','reason':'LABEL_CROSSES_PARTITION_BOUNDARY'}
            if label_end_index >= end:
                if audit is not None:audit.append(event)
                continue
            entry = observed.get((sample["symbol"], dates[index + 1]))
            final = observed.get((sample["symbol"], dates[label_end_index]))
            if entry is None or final is None:
                if audit is not None:audit.append({**event,'reason':'LABEL_ENTRY_OR_FINAL_MISSING'})
                continue
            adjustment=None
            if adjustment_context is not None:
                from .research_adjustments import adjusted_label
                window=[observed.get((sample['symbol'],dates[i])) for i in range(index+1,label_end_index+1)]
                if any(row is None for row in window):
                    if audit is not None:audit.append({**event,'reason':'ADJUSTED_LABEL_WINDOW_MISSING'})
                    continue
                adjustment=adjusted_label(window,adjustment_context,{},label_available_at=final['available_at'],session_dates=dates)
            if audit is not None:audit.append({**event,'status':'LABELLED','reason':None})
            label = adjustment['log_return'] if adjustment else math.log(float(final['open'])) - math.log(float(entry['open']))
            splits[name].append({**sample, "label": label, "entry_date": dates[index + 1],
                                 "label_end": dates[label_end_index], "label_available_at": final["available_at"]})
            if adjustment:
                splits[name][-1]['research_label']=adjustment
                splits[name][-1]['label_available_at']=adjustment['availability_at']
    coverage = {}
    for name in bounds:
        events = [event for event in audit[audit_start:] if event['partition'] == name]
        reasons = Counter(event['reason'] for event in events if event['status'] == 'EXCLUDED')
        purged = reasons.get('LABEL_CROSSES_PARTITION_BOUNDARY', 0)
        denominator = len(events) - purged
        coverage[name] = {
            'feature_ready_candidates': len(events), 'boundary_purged': purged,
            'within_boundary_candidates': denominator, 'labelled': len(splits[name]),
            'unavailable_labels': denominator - len(splits[name]), 'reason_counts': dict(reasons),
            'label_coverage_ratio': len(splits[name]) / denominator if denominator else None,
            'status': 'PARTIAL_OBSERVED_LABELS' if denominator > len(splits[name]) else 'OBSERVED_LABELS_ONLY',
        }
    label_coverage = {
        'version': 'feature-ready-label-coverage-v1', 'metric_scope': 'OBSERVED_LABELS_ONLY',
        'denominator': 'FEATURE_READY_WITHIN_PARTITION_LABEL_BOUNDARY_NOT_FULL_UNIVERSE',
        'universe_completeness': 'UNVERIFIED',
        'outside_partition_candidates': len(records) - sum(v['feature_ready_candidates'] for v in coverage.values()),
        'partitions': coverage,
        'warning': 'Future label availability selects the evaluated sample. Missing terminal returns are not imputed; full coverage does not verify delisted/unreported securities.',
    }
    summary = {name: {"count": len(samples), "start_date": dates[start] if start < n else None,
                      "end_date": dates[end - 1] if end > start else None,
                      "feature_start": samples[0]["date"] if samples else None,
                      "feature_end": samples[-1]["date"] if samples else None,
                      "maximum_label_end": max((s["label_end"] for s in samples), default=None),
                      "maximum_label_available_at": max((s["label_available_at"] for s in samples),
                                                        key=datetime.fromisoformat, default=None)}
               for name, samples in splits.items() for start, end in [bounds[name]]}
    return splits, {"policy": "chronological-60-20-20-v1", "gap_sessions": gap,
                    "label_end_must_precede_partition_boundary": True, "partitions": summary, "label_coverage": label_coverage}


def fit_ridge(samples, alpha):
    x = np.asarray([sample["x"] for sample in samples], dtype=np.float64)
    y = np.asarray([sample["label"] for sample in samples], dtype=np.float64)
    mean, scale = x.mean(axis=0), x.std(axis=0, ddof=0)
    scale = np.where(scale < 1e-12, 1.0, scale)
    z = (x - mean) / scale
    intercept = float(y.mean())
    beta = np.linalg.solve(z.T @ z + alpha * np.eye(z.shape[1]), z.T @ (y - intercept))
    params = {"alpha": alpha, "mean": mean.tolist(), "scale": scale.tolist(),
              "coefficients": beta.tolist(), "intercept": intercept, "fitted_rows": len(samples)}
    if not all(math.isfinite(v) for a in [params["mean"], params["scale"], params["coefficients"], [intercept]] for v in a):
        fail("MODEL_NUMERICAL_FAILURE", "模型参数存在非有限值")
    return params


def predict_values(params, x):
    values = np.asarray(x, dtype=np.float64)
    if values.ndim != 2 or values.shape[1] != len(params["mean"]) or not np.isfinite(values).all():
        fail("MODEL_FEATURE_SCHEMA", "预测特征列数或数值不符合不可变模型契约")
    result = ((values - np.asarray(params["mean"])) / np.asarray(params["scale"])) @ np.asarray(params["coefficients"]) + params["intercept"]
    if not np.isfinite(result).all():
        fail("MODEL_NONFINITE_PREDICTION", "模型预测存在非有限值")
    return result


def metrics(samples, params):
    if not samples:
        return {"count": 0, "mse": None, "mae": None, "correlation": None, "status": "INSUFFICIENT_EVIDENCE"}
    predicted = predict_values(params, [sample["x"] for sample in samples])
    actual = np.array([sample["label"] for sample in samples], dtype=np.float64)
    error = predicted - actual
    correlation = None
    if len(samples) > 2 and actual.std() > 1e-12 and predicted.std() > 1e-12:
        correlation = float(np.corrcoef(actual, predicted)[0, 1])
        if not math.isfinite(correlation):
            correlation = None
    return {"count": len(samples), "mse": float(np.mean(error ** 2)),
            "mae": float(np.mean(np.abs(error))), "correlation": correlation,
            "status": "DIAGNOSTIC_ONLY", "units": "log_return", "costs_included": False}


def train_select(splits, config, deadline=None):
    """The selector's signature excludes test samples, enforcing the boundary."""
    candidates = []
    for alpha in config.candidate_alphas:
        _deadline(deadline)
        params = fit_ridge(splits["train"], alpha)
        validation = metrics(splits["validation"], params)
        candidates.append({"alpha": alpha, "parameters": params, "validation": validation, "status": "COMPLETED"})
    chosen = min(candidates, key=lambda candidate: (candidate["validation"]["mse"], candidate["alpha"]))
    return chosen, [{key: value for key, value in candidate.items() if key != "parameters"} for candidate in candidates]


def _artifact_bytes(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _publish_artifact(var_dir, obj, owner_id, task_id):
    raw = _artifact_bytes(obj)
    sha = hashlib.sha256(raw).hexdigest()
    def validate(path):
        parsed = json.loads(path.read_text(), parse_constant=lambda _: (_ for _ in ()).throw(ValueError('nonfinite model')))
        _validate_artifact_format(parsed)
        if not isinstance(parsed.get('feature_order'), list):
            raise ValueError('invalid model structure')
    publication = stage_file(var_dir, 'model', owner_id, task_id, lambda path: path.write_bytes(raw), validate, f'models/model_{sha}.json')
    return {'path': publication['path'], 'sha256': sha, 'format': 'json', 'immutable': True}, publication


def load_model(var_dir, artifact):
    base = Path(var_dir).resolve()
    path = (base / artifact["path"]).resolve()
    if not path.is_relative_to(base / "models") or not path.is_file():
        fail("MODEL_ARTIFACT_MISSING", "模型文件缺失或路径越界", 409)
    raw = path.read_bytes()
    if digest(raw) != artifact["sha256"]:
        fail("MODEL_ARTIFACT_INTEGRITY", "模型文件校验失败，禁止推理", 409)
    verify_registered_path(var_dir, artifact["path"], artifact["sha256"])
    obj = json.loads(raw)
    _validate_artifact_format(obj)
    if obj.get('feature_set_snapshot'):
        from .feature_sets import validate_snapshot
        validate_snapshot(obj['feature_set_snapshot'])
    if obj.get("environment") != _model_identity(obj.get("feature_set_snapshot"), 'qlib' if obj.get('model_type') == 'qlib_ridge' else 'native_ridge'):
        fail("MODEL_ARTIFACT_ENVIRONMENT", "模型运行代码或依赖版本已变化，请先建立并验证新版本", 409)
    return obj


def _detail(var_dir, experiment_id):
    # Workers use a read-only connection; API publishers own all mutations.
    path = Path(var_dir) / "business.sqlite"
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT metadata FROM model_experiments WHERE id=?", (experiment_id,)).fetchone()
        if not row:
            fail("MODEL_EXPERIMENT_NOT_FOUND", "模型实验不存在", 404)
        result = json.loads(row["metadata"])
        if result.get("job_id") and result["status"] not in {"COMPLETED", "INSUFFICIENT_EVIDENCE"}:
            job = conn.execute("SELECT status,error FROM jobs WHERE id=?", (result["job_id"],)).fetchone()
            if job:
                result["status"] = job["status"]
                if job["error"]:
                    result["failure"] = {"code": "MODEL_JOB_FAILED", "message": job["error"]}
        return result


def _source_identity():
    lock = Path(__file__).resolve().parents[2] / "requirements.txt"
    return {"code_sha256": digest(Path(__file__).read_bytes()),
            "dependency_lock_sha256": digest(lock.read_bytes()) if lock.exists() else None,
            "python": platform.python_version(), "numpy": np.__version__}


@router.get("/models/capabilities")
def capabilities():
    try:
        from .qlib_research import dependencies
        qlib_state = {'status': 'AVAILABLE_SYNTHETIC_BOUNDED', 'installed': dependencies()}
    except (ImportError, ValueError):
        qlib_state = {'status': 'DEPENDENCIES_UNAVAILABLE', 'installed': None}
    return {"implementation_version": VERSION, "market": "A-share-mainboard", "frequency": "daily",
            "model_types": [{"id": "ridge", "status": "AVAILABLE"}, {"id": "lightgbm", "status": "NOT_CONFIGURED"},
                            {"id": "qlib", **qlib_state, 'framework': 'qlib', 'model': 'official-ridge', 'max_rows': 2000,
                             'scope': 'SYNTHETIC_ONLY_NO_AUTO_PROMOTION', 'alpha158': 'NOT_RUN'}],
            "factors": [{"id": key, **value, "version": VERSION, "unit": "dimensionless",
                         "max_future_offset": 0, "missing_policy": "omit_sample", "window_unit": "snapshot_sessions"}
                        for key, value in FACTOR_REGISTRY.items()],
            "candidate_alphas": ALPHAS, "max_candidates": 8, "max_rows": MAX_ROWS, "max_seconds": MAX_SECONDS,
            "execution": "bounded_leased_worker_trusted_components", "arbitrary_code_execution": False,
            "external_llm": {"status": "NOT_CONFIGURED", "calls": 0},
            "allowed_modes": ["research"], "auto_promotion": False,
            "holdout_policy": "record_each_access; repeated snapshot windows are exploratory; no production evidence"}


def _prediction_preview_arguments(body,request):
    meta=get_dataset_manifest(request.app.state.var_dir,body.dataset_id)
    from .research_access import read_bounds
    read_bounds(request.app.state.var_dir,meta)
    from .data_withdrawals import assert_dataset_active
    assert_dataset_active(request.app.state.var_dir,body.dataset_id)
    from .model_config import get_version
    published=get_version(request.app.state.var_dir,body.configuration_version_id) if body.configuration_version_id else None
    parameters=published['parsed'] if published else body.model_dump(mode='json')
    view=None
    if body.research_view_id:
        from .portfolio_research import read_object
        from .research_views import _sources,transform_identity
        from .research_adjustments import AdjustmentView
        view=read_object(request.app.state.var_dir,body.research_view_id,'research_view')
        if view['content']['dataset_id']!=body.dataset_id or view['content']['dataset_sha256']!=meta['content_sha256'] or view['content']['transform_sha256']!=transform_identity():pp.fail('PREDICTION_VIEW_IDENTITY')
        _sources(request.app.state.var_dir,AdjustmentView.model_validate(view['content']['spec']))
    feature_snapshot=None
    if body.feature_set_version_id:
        from .feature_sets import load_snapshot
        feature_snapshot=load_snapshot(request.app.state.var_dir,body.feature_set_version_id)
    identity={'dataset_id':meta['id'],'data_sha256':meta['sha256'],'content_sha256':meta['content_sha256'],
              'configuration_version_sha256':published['sha256'] if published else None,
              'research_view':view['content_sha256'] if view else None,'environment':_model_identity(feature_snapshot, body.framework)}
    if feature_snapshot: identity['feature_set_snapshot']=feature_snapshot
    budget={'authority':'MODEL_TRAINING_BUDGET','limits':{k:parameters[k] for k in ('max_rows','max_seconds')},'campaign_id':None}
    return identity,budget

@router.post('/model-experiments/preview')
def preview_experiment(body:ModelExperiment,request:Request):
    identity,budget=_prediction_preview_arguments(body,request)
    return pp.preview(body,'MODEL',identity,budget)

@router.post("/model-experiments", status_code=201)
@coordinated_mutation
def create_experiment(body: ModelExperiment, request: Request):
    from .model_config import get_version, PARAMETERS
    protocol_preview=pp.prepare(body,'MODEL',*_prediction_preview_arguments(body,request)) if body.prediction_protocol is not None else pp.prepare(body,'MODEL',{}, {})
    published = get_version(request.app.state.var_dir, body.configuration_version_id) if body.configuration_version_id else None
    if published:
        explicit = body.model_dump()
        if any(explicit[key] != published['parsed'][key] for key in PARAMETERS if key in body.model_fields_set):
            fail('CONFIG_INLINE_CONFLICT','内联模型参数与已选发布版本冲突，请明确选择版本',409)
        body = ModelExperiment.model_validate({'name':body.name,'dataset_id':body.dataset_id,'research_view_id':body.research_view_id,'prediction_protocol':body.prediction_protocol,**published['parsed']})
    config = body.model_dump(mode="json",exclude={'configuration_version_id'})
    snapshot={'origin':'REGISTERED_FEATURE_SET' if body.feature_set_version_id else 'PUBLISHED_VERSION' if published else 'LEGACY_INLINE_DEFAULTS',
              'version_id':published['id'] if published else None,'version_sha256':published['sha256'] if published else None,
              'effective_parameters':_effective_parameters(body),'scope':'local_model_research_only',
              'raw_input':published['raw_input'] if published else None}
    metadata = get_dataset_manifest(request.app.state.var_dir, body.dataset_id)
    if body.framework == 'qlib':
        if not metadata['synthetic']: fail('QLIB_SYNTHETIC_STAGE_ONLY', 'Qlib 首阶段仅接入明确合成数据，不能改变真实来源标记', 409)
        try: _model_identity(framework='qlib')
        except (ImportError, ValueError): fail('QLIB_DEPENDENCIES_UNAVAILABLE', '请使用已锁定的 Qlib 研究环境；不会回退到其他模型', 503)
    if metadata["row_count"] > body.max_rows:
        fail("MODEL_ROW_BUDGET", "模型研究最多允许 20,000 行，需缩小快照")
    feature_snapshot=None
    if body.feature_set_version_id:
        from .feature_sets import load_snapshot
        feature_snapshot=load_snapshot(request.app.state.var_dir,body.feature_set_version_id)
    result = {"id": uid("mex"), "name": body.name, "created_at": now(), "status": "DRAFT", "config": config,
              "config_sha256": digest(config), "configuration_snapshot":snapshot,"configuration_snapshot_sha256":digest(snapshot), "implementation_version": _implementation(config), "allowed_modes": ["research"],
              "auto_promotion": False, "external_calls": 0, "environment": _model_identity(feature_snapshot, body.framework),
              "data": {key: metadata[key] for key in ["id", "synthetic", "source", "license", "content_sha256", "sha256", "row_count"]}}
    if feature_snapshot: result['feature_set_snapshot']=feature_snapshot
    if protocol_preview is not None:result['prediction_protocol']=pp.freeze(protocol_preview,config,request.state.actor)
    if body.research_view_id:
        result['research_view_snapshot']=_research_view(request.app.state.var_dir,body.research_view_id,body.dataset_id)['snapshot']
    with db(request) as conn:
        conn.execute("INSERT INTO model_experiments VALUES(?,?,?,?,?)",
                     (result["id"], result["created_at"], result["status"], result["config_sha256"], json.dumps(result, ensure_ascii=False)))
    return result


def training_limits(result):
    config=result['config'];snapshot=result.get('configuration_snapshot') or {}
    return {'max_rows':config.get('max_rows',20000),'max_seconds':config.get('max_seconds',30),
            'max_candidates':len(config['candidate_alphas']),'configuration_version_id':snapshot.get('version_id'),
            'configuration_sha256':snapshot.get('version_sha256')}


@router.post("/model-experiments/{experiment_id}/runs", status_code=202)
@coordinated_mutation
def run_experiment(experiment_id: str, request: Request):
    from .jobs import enqueue
    var_dir = request.app.state.var_dir
    result = _detail(var_dir, experiment_id)
    _training_view(var_dir,result)
    _feature_snapshot(var_dir,result)
    if bool(result['config'].get('prediction_protocol'))!=bool(result.get('prediction_protocol')):pp.fail('PREDICTION_PROTOCOL_REQUIRED')
    if result.get("job_id"):
        # An immutable experiment has one logical job. Retry/recovery belongs to the leased queue.
        fail("MODEL_ALREADY_QUEUED", "实验已经提交，请查询原任务；修改方案须创建新版本", 409)
    metadata = get_dataset_manifest(var_dir, result["config"]["dataset_id"])
    with db(request) as conn:
        previous = conn.execute("SELECT COUNT(*) FROM model_holdout_access WHERE start_date<=? AND end_date>=?",
                                (metadata["end_date"], metadata["start_date"])).fetchone()[0]
        from .research_access import read_bounds,record_event
        read_bounds(var_dir,metadata)
        access_id = uid("holdout")
        # Reserve before any worker can inspect the final set. Failed/cancelled reservations
        # remain in the ledger; their conservatively exposed windows are not reset.
        conn.execute("INSERT INTO model_holdout_access VALUES(?,?,?,?,?,?,?,?,?)",
                     (access_id, experiment_id, metadata["id"], metadata["content_sha256"], metadata["start_date"],
                      metadata["end_date"], now(), -1, "reserved_before_worker_read"))
        record_event(var_dir,'LEGACY_MODEL_ACCESS_RESERVED',dataset_id=metadata['id'],start_date=metadata['start_date'],end_date=metadata['end_date'],actor=request.state.actor,details={'experiment_id':experiment_id,'legacy_access_id':access_id,'content_sha256':metadata['content_sha256'],'conservative_before_worker':True})
        payload={"experiment_id":experiment_id,"training_limits":training_limits(result)}
        if result.get('prediction_protocol'):
            pp.verify(result['prediction_protocol'],result['config']);payload['prediction_protocol_sha256']=result['prediction_protocol']['protocol_sha256']
        job = enqueue(request, "model_train", payload)
        result["budget_snapshot"] = job["payload"]["budget_snapshot"]
        result.update({"status": "QUEUED", "job_id": job["id"],
                       "holdout": {"access_id": access_id, "previous_overlapping_accesses": previous,
                                   "test_reused": previous > 0, "assessment": "EXPLORATORY",
                                   "independent_evaluator": False, "selection_before_access": True,
                                   "access_reservation": "conservative_overlapping_dates_across_snapshots"}})
        conn.execute("UPDATE model_experiments SET status=?,metadata=? WHERE id=?",
                     (result["status"], json.dumps(result, ensure_ascii=False), experiment_id))
    return job


def execute_model(payload, var_dir):
    """Worker computation: immutable inputs in, serializable result out; no writes."""
    started = time.monotonic()
    result = _detail(var_dir, payload["experiment_id"])
    body = ModelExperiment(**result["config"])
    if bool(result['config'].get('prediction_protocol'))!=bool(result.get('prediction_protocol')):pp.fail('PREDICTION_PROTOCOL_REQUIRED')
    if result.get('prediction_protocol'):pp.verify(result['prediction_protocol'],result['config'])
    pp.binding(result.get('prediction_protocol'),payload)
    from .model_config import PARAMETERS
    snapshot=result.get('configuration_snapshot')
    if snapshot and (digest(snapshot)!=result.get('configuration_snapshot_sha256') or snapshot.get('effective_parameters')!=_effective_parameters(body)):
        fail('MODEL_CONFIG_SNAPSHOT_INTEGRITY','实验配置与冻结运行参数不一致，禁止训练',409)
    if digest(result['config'])!=result['config_sha256']:fail('MODEL_CONFIG_INTEGRITY','实验配置摘要不一致',409)
    feature_snapshot=_feature_snapshot(var_dir,result)
    if result["environment"] != _model_identity(feature_snapshot, body.framework):
        raise ValueError("MODEL_ENVIRONMENT_CHANGED: 代码或依赖已改变，请创建新实验")
    if result.get('budget_snapshot'):
        from .budgets import verify_training_snapshot
        verify_training_snapshot(var_dir,result['budget_snapshot'])
    if result.get('budget_snapshot') != payload.get('budget_snapshot'):
        fail('MODEL_BUDGET_SNAPSHOT_INTEGRITY','任务预算快照与实验不一致',409)
    research=_training_view(var_dir,result)
    rows, metadata = _validated_rows(var_dir, body.dataset_id,max_rows=body.max_rows,adjusted=research is not None)
    if body.framework == 'qlib' and not metadata['synthetic']:
        fail('QLIB_SYNTHETIC_STAGE_ONLY', 'Qlib 首阶段不得执行非合成材料', 409)
    if metadata["sha256"] != result["data"]["sha256"]:
        raise ValueError("MODEL_DATA_CHANGED: 输入快照摘要不一致")
    result['run_manifest']={'experiment_id':result['id'],'job_id':result.get('job_id'),
                            'configuration_snapshot':result.get('configuration_snapshot'),
                            'budget_snapshot':result.get('budget_snapshot')}
    if result.get('prediction_protocol'):result['run_manifest']['prediction_protocol_sha256']=result['prediction_protocol']['protocol_sha256']
    label_audit=[] if result.get('prediction_protocol') else None
    if research:
        records, dates, observed, excluded = feature_rows(rows, body, started + body.max_seconds,
            session_dates=research['session_dates'],adjustment_context=research['context'])
        splits, protocol = labelled_splits(records, dates, observed, body,research['context'],audit=label_audit)
    else:
        sessions = body.qlib_session_dates if body.framework == 'qlib' else metadata.get('session_dates')
        records, dates, observed, excluded = feature_rows(rows, body, started + body.max_seconds,
            **({'feature_set_snapshot':feature_snapshot} if feature_snapshot else {}), **({'session_dates':sessions} if sessions is not None else {}))
        splits, protocol = labelled_splits(records, dates, observed, body,audit=label_audit)
    result.update({"split_protocol": protocol, "excluded_samples": excluded,
                   "label": {"decision_time": "after_daily_publication_at_session_end", "entry_reference": "next_session_open",
                             "label_end": "open_at_t_plus_horizon_plus_1", "horizon": body.horizon,
                             "return_type": "log_return", "price_basis": "raw", "unit": "dimensionless",
                             "tradability_assumed": False}})
    if research:
        result['label'].update(price_basis='RAW_OPEN_PLUS_GROSS_ENTITLEMENTS',return_type='log_BUY_HOLD_GROSS_CASH_RETAINED')
    minimums = {"train": max(12, len(_feature_order(body,feature_snapshot)) * 3), "validation": 4, "test": 4}
    insufficient = [f"{name}: {len(splits[name])} < {minimum}" for name, minimum in minimums.items() if len(splits[name]) < minimum]
    if insufficient:
        result.update({"status": "INSUFFICIENT_EVIDENCE", "evidence": {"decision": "INSUFFICIENT_EVIDENCE", "reasons": insufficient}, "candidates": [], "artifact": None})
        if result.get('prediction_protocol'):
            partition=protocol['partitions']['test']
            sessions=[d for d in dates if partition['start_date'] is not None and partition['end_date'] is not None and partition['start_date']<=d<=partition['end_date']]
            result['prediction_evaluation']=pp.evaluate(result['prediction_protocol'],[],sessions,{'feature_exclusions':excluded,'label_stage':label_audit,'reason':'MODEL_NOT_FITTED_INSUFFICIENT_SAMPLES'},result['id'],result['job_id'],started+body.max_seconds)
        result["result_sha256"] = digest(result)
        return result
    qlib_state = None
    if body.framework == 'qlib':
        from .qlib_research import managed_training
        chosen, candidates, qlib_state = managed_training(rows, metadata, body)
    else:
        chosen, candidates = train_select({"train": splits["train"], "validation": splits["validation"]}, body, started + body.max_seconds)
    result.update({"candidates": candidates, "selected_alpha": chosen["alpha"], "selection_metric": "validation_mse",
                   "training": metrics(splits["train"], chosen["parameters"]), "validation": chosen["validation"]})
    # Only the frozen winner plus the preregistered fixed baseline accesses final labels.
    result["test"] = metrics(splits["test"], chosen["parameters"])
    baseline = {"mean": chosen["parameters"]["mean"], "scale": chosen["parameters"]["scale"],
                "coefficients": [0.] * len(_feature_order(body,feature_snapshot)), "intercept": chosen["parameters"]["intercept"]}
    result["baseline"] = {"type": "training_mean_return", "validation": metrics(splits["validation"], baseline), "test": metrics(splits["test"], baseline)}
    manifest = {"implementation_version": _implementation(result['config']), "model_type": "qlib_ridge" if qlib_state else "ridge", "parameters": chosen["parameters"],
                "feature_order": _feature_order(body,feature_snapshot), "feature_schema_sha256": _feature_schema(body,feature_snapshot), "lookback": feature_snapshot["lookback"] if feature_snapshot else body.lookback,
                "horizon": body.horizon, "label": result["label"], "split_protocol": protocol,
                "information_available_at": max((protocol["partitions"][name]["maximum_label_available_at"]
                                                  for name in ("train", "validation")), key=datetime.fromisoformat),
                "input": result["data"], "universe": sorted({row["symbol"] for row in rows}),
                "market": "A-share-mainboard", "frequency": "daily", "allowed_modes": ["research"],
                "seed": 0, "randomness_used": False, "selection": {"criterion": "validation_mse", "candidates": body.candidate_alphas},
                "configuration_snapshot":result.get("configuration_snapshot"),"configuration_snapshot_sha256":result.get("configuration_snapshot_sha256"),
                "environment": result["environment"], "reproducibility": "same_snapshot_and_locked_environment",
                "training_sample_sha256": digest(splits["train"]), "preprocessing_fit_partition": "train"}
    if qlib_state: manifest['qlib_state'] = qlib_state
    if result.get('prediction_protocol'):
        manifest['prediction_protocol_sha256']=result['prediction_protocol']['protocol_sha256']
        result['prediction_evaluation']=pp.model_evaluation(result['prediction_protocol'],splits,dates,protocol,excluded,chosen['parameters'],result['id'],result['job_id'],started+body.max_seconds,label_audit=label_audit)
        manifest['prediction_evaluation_sha256']=digest(result['prediction_evaluation'])
    _deadline(started + body.max_seconds)
    if research:manifest['research_view_snapshot']=research['snapshot']
    if feature_snapshot: manifest["feature_set_snapshot"]=feature_snapshot
    result["model_artifact"] = manifest
    reasons = ["合成数据仅验证软件" if metadata["synthetic"] else "导入数据的历史股票池、公司行为与日历未经外部核验",
               "预测误差属于诊断，未验证成本后交易表现或前向影子结果", "最终测试由可信组件读取，尚无独立受保护评价服务"]
    if result["holdout"]["test_reused"]:
        reasons.append("该数据窗口已被预留或查看，不再是未触碰保留集")
    result.update({"status": "COMPLETED", "evidence": {"decision": "INSUFFICIENT_EVIDENCE", "reasons": reasons},
                   "candidate_count": len(candidates)})
    if result.get("publication_ref"):
        verify_publication(var_dir, result["publication_ref"])
    result["result_sha256"] = digest(result)
    return result


def publish_model(payload, result, var_dir):
    """Fenced API publisher invoked inside the job completion transaction."""
    previous = _detail(var_dir, payload["experiment_id"])
    from .data_withdrawals import assert_dataset_active
    assert_dataset_active(var_dir,previous["config"]["dataset_id"])
    if result.get("id") != previous["id"] or result.get("config_sha256") != previous["config_sha256"]:
        raise ValueError("模型结果与不可变实验不匹配")
    if result.get("data") != previous["data"] or result.get("environment") != previous["environment"] or result.get("job_id") != previous.get("job_id"):
        raise ValueError("模型结果的输入、环境或任务不匹配")
    if result.get("result_sha256") != digest({key: value for key, value in result.items() if key != "result_sha256"}):
        raise ValueError("模型结果摘要校验失败")
    if result.get("status") not in {"COMPLETED", "INSUFFICIENT_EVIDENCE"}:
        raise ValueError("模型结果状态无效")
    if previous["status"] in {"COMPLETED", "INSUFFICIENT_EVIDENCE"}:
        if previous.get("result_sha256") != result["result_sha256"]:
            raise ValueError("禁止覆盖不可变模型实验")
        return previous
    if result.get('budget_snapshot')!=previous.get('budget_snapshot'):raise ValueError('模型预算快照与实验不匹配')
    if result.get('configuration_snapshot')!=previous.get('configuration_snapshot') or result.get('configuration_snapshot_sha256')!=previous.get('configuration_snapshot_sha256'):
        raise ValueError('模型运行配置快照与实验不匹配')
    expected_run={'experiment_id':previous['id'],'job_id':previous.get('job_id'),'configuration_snapshot':previous.get('configuration_snapshot'),'budget_snapshot':previous.get('budget_snapshot')}
    if previous.get('prediction_protocol'):
        expected_run['prediction_protocol_sha256']=previous['prediction_protocol']['protocol_sha256']
        if result.get('prediction_protocol')!=previous['prediction_protocol']:pp.fail('PREDICTION_PROTOCOL_RESULT_BINDING')
        recomputed=execute_model(payload,var_dir)
        if recomputed.get('result_sha256')!=result.get('result_sha256'):pp.fail('PREDICTION_PROTOCOL_RESULT_REPLAY')
    if result.get('run_manifest')!=expected_run:raise ValueError('模型运行清单与不可变输入不匹配')
    if previous['config'].get('framework') == 'qlib':
        if execute_model(payload, var_dir).get('result_sha256') != result.get('result_sha256'):
            fail('QLIB_WORKER_REPLAY_MISMATCH', 'Qlib 结果与当前固定来源、参数和依赖重算不一致，拒绝发布', 409)
    if previous['config'].get('research_view_id'):
        if result.get('research_view_snapshot')!=previous.get('research_view_snapshot'):fail('MODEL_RESEARCH_VIEW_INTEGRITY','研究视图快照与实验不一致',409)
        recomputed=execute_model(payload,var_dir)
        if recomputed.get('result_sha256')!=result.get('result_sha256'):fail('MODEL_RESEARCH_REPLAY_MISMATCH','调整模型结果无法由固定数据、视图和配置重算',409)
    if previous["config"].get("feature_set_version_id"):
        _feature_snapshot(var_dir,previous)
        if result.get("feature_set_snapshot")!=previous.get("feature_set_snapshot") or execute_model(payload,var_dir).get("result_sha256")!=result.get("result_sha256"):
            fail("MODEL_FEATURE_SET_REPLAY","FeatureSet model replay mismatch",409)
    published = dict(result)
    if result["status"] == "COMPLETED":
        artifact = published.pop("model_artifact")
        if artifact.get("feature_order") != _feature_order(ModelExperiment.model_validate(previous["config"]),previous.get("feature_set_snapshot")) or artifact.get("input") != previous["data"] or artifact.get("configuration_snapshot") != previous.get("configuration_snapshot"):
            raise ValueError("模型产物与特征/数据契约不一致")
        published["artifact"], published["publication_ref"] = _publish_artifact(var_dir, artifact, previous["id"], previous["job_id"])
    with database(var_dir) as conn:
        conn.execute("UPDATE model_holdout_access SET selected_alpha=?,purpose=? WHERE id=? AND experiment_id=?",
                     (result.get("selected_alpha", -1), "final_selected_model_diagnostic" if result["status"] == "COMPLETED" else "insufficient_samples_not_evaluated",
                      previous["holdout"]["access_id"], previous["id"]))
        conn.execute("UPDATE model_experiments SET status=?,metadata=? WHERE id=?",
                     (published["status"], json.dumps(pending_value(published) if published.get("publication_ref") else published, ensure_ascii=False, allow_nan=False), published["id"]))
        if published.get("publication_ref"):
            bind_after_commit(var_dir, published["publication_ref"]["publication_id"])
    return published


def _verify_model_reference(var_dir, result):
    pending_guard(result)
    if result.get('publication_ref'):
        try:
            verify_publication(var_dir, result['publication_ref'])
        except HTTPException as exc:
            if isinstance(exc.detail, dict) and exc.detail.get('code') == 'ARTIFACT_CONTENT_INTEGRITY':
                fail('MODEL_ARTIFACT_INTEGRITY', '模型文件校验失败，禁止推理', 409)
            raise


def verify_model_report_identity(var_dir, result):
    """Reconstruct the hashed worker report from actual immutable model bytes.

    Publication adds storage identities but must not change numerical or evidence
    content. Reading a claimed hash alone cannot verify mutable DB metadata.
    """
    _verify_model_reference(var_dir,result)
    if result.get('status')!='COMPLETED' or not result.get('artifact'):
        fail('MODEL_NOT_AVAILABLE','实验未生成可核验的已完成模型报告',409)
    model=load_model(var_dir,result['artifact'])
    if bool(result['config'].get('prediction_protocol'))!=bool(result.get('prediction_protocol')):pp.fail('PREDICTION_PROTOCOL_REQUIRED')
    original={key:value for key,value in result.items()
              if key not in {'artifact','publication_ref','publication_intent','result_sha256'}}
    original['model_artifact']=model
    if not result.get('result_sha256') or digest(original)!=result['result_sha256']:
        fail('MODEL_REPORT_INTEGRITY','模型报告内容与原运行摘要不一致，禁止将预测或血缘标为可信',409)
    if result.get('prediction_protocol'):
        pp.verify(result['prediction_protocol'],result['config'])
        if model.get('prediction_protocol_sha256')!=result['prediction_protocol']['protocol_sha256'] or model.get('prediction_evaluation_sha256')!=digest(result.get('prediction_evaluation')):pp.fail('PREDICTION_MODEL_ARTIFACT_BINDING')
    return model


def _public_detail(var_dir, experiment_id):
    result = _detail(var_dir, experiment_id)
    if result.get('publication_ref') or result.get('publication_intent'):
        try:
            verify_model_report_identity(var_dir, result)
            result['publication_status'] = 'PUBLISHED'
        except HTTPException as exc:
            result['published_status'] = result['status']
            result['status'] = 'BLOCKED'
            result['publication_status'] = 'BLOCKED'
            result['integrity_error'] = exc.detail
    elif result.get('artifact'):
        try:
            verify_model_report_identity(var_dir,result)
            result['publication_status']='LEGACY_DOMAIN_RECORD'
        except HTTPException as exc:
            result['published_status']=result['status'];result['status']='BLOCKED'
            result['publication_status']='BLOCKED';result['integrity_error']=exc.detail
    from .research_access import model_exposure
    result["current_holdout_exposure"] = model_exposure(var_dir, experiment_id, result.get("holdout", {}).get("access_id"))
    from .data_withdrawals import impact_overlay
    from .research_views import research_source_overlay
    return research_source_overlay(var_dir,impact_overlay(var_dir,result,[result['config']['dataset_id']]),[result.get('research_view_snapshot')])


@router.get("/model-experiments")
def list_experiments(request: Request):
    with db(request) as conn:
        ids = [row["id"] for row in conn.execute("SELECT id FROM model_experiments ORDER BY created_at DESC LIMIT 200")]
    return {"items": [_public_detail(request.app.state.var_dir, experiment_id) for experiment_id in ids]}


@router.get("/model-experiments/{experiment_id}")
def experiment_detail(experiment_id: str, request: Request):
    return _public_detail(request.app.state.var_dir, experiment_id)


@router.get("/model-experiments/{experiment_id}/artifact")
def model_artifact(experiment_id: str, request: Request):
    result = _detail(request.app.state.var_dir, experiment_id)
    if result["status"] != "COMPLETED" or not result.get("artifact"):
        fail("MODEL_NOT_AVAILABLE", "实验未生成可用模型", 409)
    return verify_model_report_identity(request.app.state.var_dir,result)


def prediction_feature_lineage(records, dates, observed, config, model):
    """Exact deterministic dependencies, outside the numerical training artifact."""
    snapshot=model.get('feature_set_snapshot')
    if getattr(config, 'feature_set_version_id', None):
        from .feature_sets import validate_snapshot
        validate_snapshot(snapshot)
        if snapshot['version_id']!=config.feature_set_version_id or model['feature_order']!=snapshot['columns'] or model['feature_schema_sha256']!=snapshot['schema_hash']:
            fail('MODEL_FEATURE_SCHEMA','FeatureSet artifact schema mismatch',409)
        features=[]
        for sample in records:
            index=sample['date_index'];symbol=sample['symbol']
            window=[observed.get((symbol,dates[i])) for i in range(index-snapshot['lookback'],index+1)]
            references=[];positions={};inputs={}
            for name,definition,dependency in zip(snapshot['columns'],snapshot['definitions'],sample['feature_dependencies']):
                indices=[]
                for position in dependency['indices']:
                    r=window[position]
                    if position not in positions:
                        positions[position]=len(references)
                        references.append({'symbol':r['symbol'],'instrument_id':r.get('instrument_id',r['symbol']),'date':r['date'],
                            'revision':r.get('revision',0),'available_at':r['available_at'],'row_sha256':digest(r)})
                    indices.append(positions[position])
                inputs[name]={'row_reference_indices':indices,'definition':definition,'schema_hash':snapshot['schema_hash'],
                    'fields':dependency['required_fields'],'reference_policy':'EXACT_EXPRESSION_DEPENDENCIES'}
            raw=sample['x'];transformed=((np.asarray(raw)-np.asarray(model['parameters']['mean']))/np.asarray(model['parameters']['scale'])).tolist()
            features.append({'symbol':symbol,'instrument_id':sample['instrument_id'],'date':sample['date'],
                'raw_values':raw,'transformed_values':transformed,'feature_order':snapshot['columns'],'row_references':references,
                'feature_inputs':inputs,'feature_available_at':sample['feature_available_at'],
                'feature_sha256':digest({'feature_order':snapshot['columns'],'values':raw,'inputs':inputs,'rows':references})})
        return features
    features=[]
    for sample in records:
        symbol=sample['symbol'];index=sample['date_index']
        window=[observed[(symbol,dates[i])] for i in range(index-config.lookback,index+1)]
        references=[];positions={}
        def reference(row):
            key=(row['symbol'],row['date'])
            if key not in positions:
                positions[key]=len(references)
                references.append({'symbol':row['symbol'],'instrument_id':row.get('instrument_id',row['symbol']),
                  'date':row['date'],'revision':row.get('revision',0),'available_at':row['available_at'],
                  'row_sha256':digest(row)})
            return positions[key]
        inputs={}
        for factor in config.factors:
            used=[window[0],window[-1]] if factor=='momentum' and not config.research_view_id else window if factor in ('momentum','volatility','volume_ratio') else [window[-1]]
            registry=ADJUSTED_FACTOR_REGISTRY if config.research_view_id else FACTOR_REGISTRY
            inputs[factor]={'row_reference_indices':[reference(row) for row in used],
                            'fields':registry[factor]['fields'],
                            'formula':registry[factor]['formula'],
                            'version':model['implementation_version']}
        raw=sample['x'];transformed=((np.asarray(raw)-np.asarray(model['parameters']['mean']))/np.asarray(model['parameters']['scale'])).tolist()
        features.append({'symbol':symbol,'instrument_id':sample['instrument_id'],'date':sample['date'],
          'raw_values':raw,'transformed_values':transformed,'feature_order':config.factors,
          'row_references':references,'feature_inputs':inputs,'feature_available_at':sample['feature_available_at'],
          'feature_sha256':digest({'feature_order':config.factors,'values':raw,'inputs':inputs,'rows':references})})
        if sample.get('research_adjustment'):
            features[-1]['research_adjustment']=sample['research_adjustment']
            features[-1]['feature_sha256']=digest({'feature_order':config.factors,'values':raw,'inputs':inputs,'rows':references,'research_adjustment':sample['research_adjustment']})
    return features


@router.post("/model-experiments/{experiment_id}/predict")
@coordinated_mutation
def predict(experiment_id: str, body: PredictionRequest, request: Request):
    result = _detail(request.app.state.var_dir, experiment_id)
    if result["status"] != "COMPLETED" or not result.get("artifact"):
        fail("MODEL_NOT_AVAILABLE", "实验未生成可用模型", 409)
    _verify_model_reference(request.app.state.var_dir, result)
    from .data_withdrawals import assert_dataset_active
    assert_dataset_active(request.app.state.var_dir,result['config']['dataset_id'])
    model = verify_model_report_identity(request.app.state.var_dir,result)
    config = ModelExperiment(**result["config"])
    if config.framework == 'qlib' and body.dataset_id != config.dataset_id:
        fail('QLIB_FROZEN_SNAPSHOT_ONLY', 'Qlib 首阶段仅对同一冻结切片生成标准预测；新快照须另建显式会话实验', 409)
    training_research=_training_view(request.app.state.var_dir,result)
    if bool(body.research_view_id)!=bool(training_research):fail('MODEL_RESEARCH_VIEW_REQUIRED','调整模型须显式选择预测研究视图；原价模型不能混入调整视图',409)
    research=_research_view(request.app.state.var_dir,body.research_view_id,body.dataset_id) if body.research_view_id else None
    if model.get('research_view_snapshot')!=result.get('research_view_snapshot'):fail('MODEL_RESEARCH_VIEW_INTEGRITY','模型产物与训练研究视图不一致',409)
    feature_snapshot=_feature_snapshot(request.app.state.var_dir,result)
    if model.get("feature_set_snapshot")!=feature_snapshot: fail("MODEL_FEATURE_SET_INTEGRITY","Artifact FeatureSet mismatch",409)
    if model["feature_order"] != _feature_order(config,feature_snapshot) or _feature_schema(config,feature_snapshot) != model["feature_schema_sha256"]:
        fail("MODEL_FEATURE_SCHEMA", "模型特征顺序与实验契约不一致", 409)
    rows, metadata = _validated_rows(request.app.state.var_dir, body.dataset_id, body.as_of,adjusted=research is not None)
    if metadata["synthetic"] != model["input"]["synthetic"]:
        fail("MODEL_PROVENANCE_MISMATCH", "模型训练数据与预测数据的合成/真实声明不一致", 409)
    if set(row["symbol"] for row in rows) - set(model["universe"]):
        fail("MODEL_UNIVERSE_MISMATCH", "预测快照包含模型未登记的证券", 409)
    sessions=config.qlib_session_dates if config.framework == 'qlib' else research['session_dates'] if research else metadata.get('session_dates')
    if sessions is not None and body.as_of:
        cutoff_date=body.as_of.astimezone(SHANGHAI).date().isoformat()
        sessions=[date for date in sessions if date<=cutoff_date]
    records, dates, observed, excluded = feature_rows(rows, config, time.monotonic() + config.max_seconds,sessions,adjustment_context=research["context"] if research else None,decision_cutoff=body.as_of,**({"feature_set_snapshot":feature_snapshot} if feature_snapshot else {}))
    latest = dates[-1] if dates else None
    records = [sample for sample in records if sample["date"] == latest]
    information_available_at = datetime.fromisoformat(model["information_available_at"])
    # Validation labels influence alpha selection just as training labels influence
    # coefficients. Both must be known at the actual prediction cutoff. A late
    # as_of cannot make stale feature rows into valid earlier historical predictions.
    decision_time = None
    if latest:
        session_end = datetime.combine(datetime.fromisoformat(latest).date(), day_time.max, SHANGHAI)
        decision_time = min(body.as_of, session_end) if body.as_of else session_end
        if decision_time < information_available_at:
            fail("MODEL_NOT_AVAILABLE_AT_DECISION", "该推理时点早于训练或验证选参标签的实际可用时间，禁止历史前视推理", 409)
    if model['model_type'] == 'qlib_ridge':
        from .qlib_research import predict_artifact
        scores = predict_artifact(model, records)
    else:
        scores = predict_values(model["parameters"], [sample["x"] for sample in records]).tolist() if records else []
    batch = {"batch_id": uid("prediction"), "model_id": experiment_id, "feature_set_id": model["feature_schema_sha256"],
            "snapshot_id": body.dataset_id, "synthetic": metadata["synthetic"], "source": metadata["source"],
            "model_training_synthetic": model["input"]["synthetic"],
            "generated_at": now(), "decision_time": decision_time.isoformat() if records else None,
            "model_information_available_at": model["information_available_at"],
            "horizon": model["horizon"], "score_semantics": "predicted_log_return_next_open_to_future_open",
            "quality_status": "PASS" if records else "INSUFFICIENT_EVIDENCE", "excluded_samples": excluded,
            "reference_version_id": metadata.get("reference_version_id"),
            "rows": [{"instrument_id": row.get("instrument_id", row["symbol"]), "date": row["date"], "score": score, "uncertainty": None,
                      "feature_available_at": row["feature_available_at"]} for row, score in zip(records, scores)],
            "allowed_modes": ["research"], "trading_authorized": False,
            "limitations": ["预测值不等于可交易收益，未提供校准置信区间", "该接口不读取未来标签"]}

    if research:
        batch.update(research_view_id=body.research_view_id,research_view_snapshot=research['snapshot'],training_research_view_snapshot=training_research['snapshot'],score_semantics='predicted_log_BUY_HOLD_GROSS_CASH_RETAINED_next_open_to_future_open')
    features=prediction_feature_lineage(records,dates,observed,config,model)
    for index,(row,feature) in enumerate(zip(batch['rows'],features)):
        identifier=batch['batch_id']+':'+str(index)
        row['prediction_id']=identifier;row['symbol']=feature['symbol'];feature['prediction_id']=identifier
    preprocessor={'type':'train_only_standard_scaler','mean':model['parameters']['mean'],'scale':model['parameters']['scale'],
                  'training_sample_sha256':model['training_sample_sha256'],'feature_order':model['feature_order']}
    if model['model_type'] == 'qlib_ridge':
        preprocessor['type'] = 'qlib_ZScoreNorm_train_only'
        batch['research_framework'] = {'name': 'qlib', 'model': 'official-ridge', 'version': '0.9.7'}
    preprocessor['sha256']=digest(preprocessor)
    lineage={'schema_version':'local-model-prediction-lineage-v1','model_artifact':result['artifact'],
             'model_publication_ref':result.get('publication_ref'),'configuration_snapshot':result.get('configuration_snapshot'),
             'configuration_sha256':digest(result.get('configuration_snapshot')),
             'legacy_config_sha256':result['config_sha256'],'run_id':result.get('job_id'),
             'run_manifest_sha256':digest(result.get('run_manifest')),
             'training_dataset_id':result['config']['dataset_id'],'prediction_dataset_id':body.dataset_id,
             'preprocessor':preprocessor,'features':features,
             'report':{'experiment_id':experiment_id,'result_sha256':result.get('result_sha256')},
             'limitations':['本地日线预审因子；供应商请求未接入时不得伪造请求身份','合成或导入来源不等于独立外部核验']}
    if research:lineage.update(training_research_view_snapshot=training_research['snapshot'],prediction_research_view_snapshot=research['snapshot'])
    from .prediction_lineage import persist_prediction
    return persist_prediction(request,batch,lineage)
