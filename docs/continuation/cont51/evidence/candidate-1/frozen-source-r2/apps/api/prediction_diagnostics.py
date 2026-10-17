"""Bounded shared prediction diagnostics. Labels are not executable net returns."""
from __future__ import annotations
import time as clock
from datetime import date, datetime, time
from decimal import Decimal, localcontext
from collections import Counter, defaultdict
from typing import Literal
from zoneinfo import ZoneInfo
from pydantic import BaseModel, ConfigDict, Field, model_validator, field_validator
from .core import digest

VERSION = 'prediction-diagnostics-v1'
TZ = ZoneInfo('Asia/Shanghai')


def day(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError('CANONICAL_SESSION_DATE_REQUIRED')
    return value


def instant(value):
    if isinstance(value, str) and len(value) == 10:
        return datetime.combine(date.fromisoformat(day(value)), time.max, TZ)
    result = datetime.fromisoformat(value) if isinstance(value, str) else value
    if not isinstance(result, datetime) or result.tzinfo is None or result.utcoffset() is None:
        raise ValueError('AWARE_CUTOFF_REQUIRED')
    return result


class DiagnosticWindow(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    id: str = Field(min_length=1, max_length=80)
    start: str
    end: str

    @field_validator('start', 'end')
    @classmethod
    def dates(cls, value):
        return day(value)

    @model_validator(mode='after')
    def ordered(self):
        if self.start > self.end:
            raise ValueError('WINDOW_REVERSED')
        return self


class PredictionDiagnosticSpec(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    version: Literal['prediction-diagnostics-v1'] = VERSION
    group_count: int = Field(ge=2, le=10)
    score_direction: Literal['HIGHER_IS_BETTER', 'LOWER_IS_BETTER']
    minimum_cross_section: int = Field(ge=3, le=20000)
    minimum_group_size: int = Field(ge=1, le=20000)
    windows: list[DiagnosticWindow] = Field(default_factory=list, max_length=24)

    @model_validator(mode='after')
    def windows_valid(self):
        ordered = sorted(self.windows, key=lambda w: w.start)
        if len({w.id for w in ordered}) != len(ordered):
            raise ValueError('DUPLICATE_WINDOW_ID')
        if any(a.end >= b.start for a, b in zip(ordered, ordered[1:])):
            raise ValueError('OVERLAPPING_WINDOWS')
        return self


def number(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        raise ValueError('FINITE_SCORE_OR_LABEL_REQUIRED')
    result = Decimal(str(value))
    if not result.is_finite() or abs(result) > Decimal('1e100'):
        raise ValueError('FINITE_BOUNDED_SCORE_OR_LABEL_REQUIRED')
    return result


def corr(x, y):
    if len(x) < 3:
        return None
    mx, my = sum(x)/len(x), sum(y)/len(y)
    xx, yy = sum((v-mx)**2 for v in x), sum((v-my)**2 for v in y)
    return str(sum((a-mx)*(b-my) for a, b in zip(x, y))/(xx*yy).sqrt()) if xx and yy else None


def ranks(values):
    counts = Counter(values); before = 0; ranked = {}
    for value in sorted(counts):
        ranked[value] = Decimal(before) + Decimal(counts[value]+1)/2
        before += counts[value]
    return [ranked[value] for value in values]


def _measure(rows, minimum):
    usable = [r for r in rows if r['label_status'] == 'MATURE']
    x, y = [number(r['score']) for r in usable], [number(r['label']) for r in usable]
    n = len(usable)
    eligible = n >= minimum
    return {'registered_predictions': len(rows), 'mature_labels': n,
            'missing_label_count': len(rows)-n,
            'missing_label_rate': str(Decimal(len(rows)-n)/len(rows)) if rows else None,
            'ic': corr(x, y) if eligible else None,
            'rank_ic': corr(ranks(x), ranks(y)) if eligible else None,
            'mse': str(sum((a-b)**2 for a, b in zip(x,y))/n) if eligible else None,
            'mae': str(sum(abs(a-b) for a,b in zip(x,y))/n) if eligible else None,
            'status': 'AVAILABLE_DIAGNOSTIC' if eligible and corr(x,y) is not None else 'UNKNOWN',
            'reason': 'INSUFFICIENT_MATURE_CROSS_SECTION' if not eligible else 'CONSTANT_SCORE_OR_LABEL' if corr(x,y) is None else None}


def _groups(rows, config):
    n, k = len(rows), config['group_count']
    empty = {'status':'UNKNOWN','reason':'INSUFFICIENT_REGISTERED_CROSS_SECTION','items':[], 'assignments':{}, 'high_minus_low_label_mean':None}
    if n < max(config['minimum_cross_section'], k*config['minimum_group_size']):
        return empty
    ordered = sorted(rows, key=lambda r:number(r['score']), reverse=config['score_direction']=='LOWER_IS_BETTER')
    bounds = [i*n//k for i in range(k+1)]
    if any(number(ordered[b-1]['score']) == number(ordered[b]['score']) for b in bounds[1:-1]):
        return {**empty, 'reason':'TIE_CROSSES_GROUP_BOUNDARY'}
    items, assignments = [], {}
    for index in range(k):
        selected = ordered[bounds[index]:bounds[index+1]]
        mature = [r for r in selected if r['label_status']=='MATURE']
        known = len(mature)>=config['minimum_group_size']
        items.append({'group':index+1,'registered_predictions':len(selected),'mature_labels':len(mature),
                      'label_mean':str(sum((number(r['label']) for r in mature),Decimal(0))/len(mature)) if known else None,
                      'status':'AVAILABLE_DIAGNOSTIC' if known else 'UNKNOWN',
                      'reason':None if known else 'INSUFFICIENT_MATURE_GROUP',
                      'sample_ids':[r['sample_id'] for r in selected]})
        assignments.update({r['symbol']:index+1 for r in selected})
    available = items[0]['label_mean'] is not None and items[-1]['label_mean'] is not None
    return {'status':'AVAILABLE_DIAGNOSTIC' if available else 'UNKNOWN','reason':None if available else 'INSUFFICIENT_MATURE_GROUP',
            'items':items,'assignments':assignments,
            'high_minus_low_label_mean':str(Decimal(items[-1]['label_mean'])-Decimal(items[0]['label_mean'])) if available else None}


def evaluate_prediction_diagnostics(predictions, spec=None, *, evaluation_cutoff,
                                    expected_sessions=None, source=None, sample_scope='UNKNOWN', label_definition=None,
                                    score_semantics='EXPECTED_LABEL', deadline=None):
    """OOS/TEST only. A date cutoff means that Shanghai date's inclusive end.

    Scores determine groups before mature labels are considered. Rows and folds
    remain identifiable; no training, selection, cost, or approval is performed.
    """
    cutoff = instant(evaluation_cutoff); cutoff_day = cutoff.astimezone(TZ).date().isoformat()
    if not isinstance(predictions,list) or len(predictions)>20000:
        raise ValueError('PREDICTION_ROW_BUDGET')
    def checkpoint():
        if deadline is not None and clock.monotonic()>deadline:raise TimeoutError('PREDICTION_DIAGNOSTIC_TIME_BUDGET')
    checkpoint()
    if sample_scope not in ('OOS','TEST','UNKNOWN'):
        raise ValueError('OUT_OF_SAMPLE_SCOPE_REQUIRED')
    if score_semantics not in ('EXPECTED_LABEL','RANKING_ONLY'):
        raise ValueError('SCORE_SEMANTICS_REQUIRED')
    config = None if spec is None else (spec if isinstance(spec,PredictionDiagnosticSpec) else PredictionDiagnosticSpec.model_validate(spec)).model_dump(mode='json')
    axis = sorted({day(r['date']) for r in predictions}) if expected_sessions is None else list(expected_sessions)
    if len(axis)>10000 or axis!=sorted(set(axis)):
        raise ValueError('CANONICAL_UNIQUE_SESSION_AXIS_REQUIRED')
    for d in axis:day(d)
    identities, observations, rows = set(), set(), []
    future = 0
    for original in predictions:
        checkpoint()
        if not isinstance(original,dict):raise ValueError('PREDICTION_ROW_REQUIRED')
        r = dict(original)
        for key in ('sample_id','symbol'):
            if not isinstance(r.get(key),str) or not r[key] or len(r[key])>200:raise ValueError('SAMPLE_IDENTITY_REQUIRED')
        d = day(r['date']); identity = r['sample_id']; observation = (d,r['symbol'])
        if identity in identities or observation in observations:raise ValueError('DUPLICATE_PREDICTION_SAMPLE')
        identities.add(identity); observations.add(observation)
        for key in ('partition','split','sample_scope','mode'):
            if str(r.get(key,'')).upper() in ('TRAIN','TRAINING','IN_SAMPLE','VALIDATION','VALIDATE'):
                raise ValueError('IN_SAMPLE_PREDICTION_REJECTED')
        if d not in axis:raise ValueError('PREDICTION_OUTSIDE_REGISTERED_AXIS')
        score = number(r['score'])
        if d > cutoff_day:
            future += 1
            continue
        label = r.get('label'); end = r.get('label_end'); available = r.get('label_available_at')
        declared = str(r.get('label_status','')).upper()
        reason = 'LABEL_MATURITY_EVIDENCE_MISSING'
        mature = False
        if label is not None and end is not None and available is not None:
            end = day(end); available_time = instant(available)
            if len(str(available))==10:raise ValueError('LABEL_AVAILABILITY_TIMESTAMP_REQUIRED')
            if end < d:raise ValueError('LABEL_PRECEDES_PREDICTION')
            if declared not in ('','MATURE','AVAILABLE','AVAILABLE_BY_REPORT_CUTOFF'):
                reason = 'SOURCE_LABEL_UNKNOWN'
            elif end<=cutoff_day and available_time<=cutoff:
                mature = True; reason = None
            else:reason = 'LABEL_NOT_MATURE_AT_CUTOFF'
        r.update(score=str(score), label=str(number(label)) if mature else None,
                 label_status='MATURE' if mature else 'UNKNOWN',label_reason=reason)
        rows.append(r)
    axis = [d for d in axis if d<=cutoff_day]
    result = {'schema_version':VERSION,'status':'UNKNOWN','reason':None,'protocol':config,
              'source':source,'source_predictions_sha256':digest(predictions),'protocol_sha256':digest(config) if config else None,
              'sample_scope':sample_scope,'score_semantics':score_semantics,'label_definition':label_definition,'evaluation_cutoff':cutoff.isoformat(),
              'rows':rows,'coverage':{'registered_predictions':len(rows),'mature_labels':sum(r['label_status']=='MATURE' for r in rows),
              'expected_sessions':len(axis),'future_predictions_excluded':future,'denominator':'REGISTERED_OUT_OF_SAMPLE_PREDICTIONS_NOT_ALL_MARKET_SECURITIES'},
              'daily':[],'groups':[],'transitions':[],'windows':[],'summary':{},
              'window_stability_status':'UNKNOWN_NO_REGISTERED_WINDOWS' if not config or not config['windows'] else 'REGISTERED_WINDOWS_DESCRIPTIVE_ONLY',
              'definitions':{'ic':'PEARSON_BY_SESSION_ON_MATURE_PAIRED_SAMPLES','rank_ic':'PEARSON_OF_AVERAGE_TIE_RANKS_BY_SESSION',
              'mse':'MEAN_SQUARED_SCORE_MINUS_LABEL_ON_MATURE_PAIRS','mae':'MEAN_ABSOLUTE_SCORE_MINUS_LABEL_ON_MATURE_PAIRS',
              'groups':'FIXED_COUNT_EQUAL_COUNT_SCORE_GROUPS_FLOOR_BOUNDARIES_BEST_GROUP_K_TIES_CROSSING_BOUNDARY_UNKNOWN',
              'high_minus_low':'BEST_SCORE_GROUP_MEAN_LABEL_MINUS_WORST_SCORE_GROUP_MEAN_LABEL_NOT_NET_PORTFOLIO_RETURN',
              'retention':'UNCHANGED_GROUP_MEMBERS_OVER_COMMON_SYMBOLS_IN_ADJACENT_REGISTERED_SESSIONS',
              'cutoff_date':'SHANGHAI_INCLUSIVE_END_OF_DATE'},
              'limitations':['PREDICTION_DIAGNOSTICS_NOT_TRADABLE_NET_RETURN','NO_SIGNIFICANCE_OR_CAUSAL_CLAIM','NO_AUTOMATIC_PROMOTION'],
              'live_authorized':False,'research_decision':'INCONCLUSIVE'}
    if config is None or sample_scope=='UNKNOWN':
        result['reason']='NOT_REGISTERED' if config is None else 'SAMPLE_SCOPE_UNKNOWN'
        return result
    with localcontext() as ctx:
        ctx.prec = 40
        by_day = defaultdict(list)
        for row in rows:by_day[row['date']].append(row)
        for d in axis:
            checkpoint()
            metrics = _measure(by_day[d],config['minimum_cross_section'])
            metrics['error_metrics_reason'] = None if score_semantics=='EXPECTED_LABEL' else 'RANKING_SCORE_NOT_PREDICTED_LABEL'
            if score_semantics=='RANKING_ONLY':metrics.update(mse=None,mae=None)
            result['daily'].append({'date':d,**metrics})
            result['groups'].append({'date':d,**_groups(by_day[d],config)})
        for previous,current in zip(result['groups'],result['groups'][1:]):
            checkpoint()
            left,right=previous['assignments'],current['assignments'];common=sorted(set(left)&set(right))
            known=bool(common) and bool(left) and bool(right)
            kept=sum(left[s]==right[s] for s in common)
            cells=[{'from_group':a,'to_group':b,'count':sum(left[s]==a and right[s]==b for s in common)} for a in range(1,config['group_count']+1) for b in range(1,config['group_count']+1)] if known else []
            result['transitions'].append({'from_date':previous['date'],'to_date':current['date'],'status':'AVAILABLE_DIAGNOSTIC' if known else 'UNKNOWN',
              'reason':None if known else 'NO_COMMON_SYMBOLS_OR_UNKNOWN_GROUPS','common_symbol_count':len(common),'retained_count':kept if known else None,
              'retention_rate':str(Decimal(kept)/len(common)) if known else None,'migration_rate':str(Decimal(len(common)-kept)/len(common)) if known else None,'cells':cells})
        for window in config['windows']:
            checkpoint()
            points=[r for r in result['daily'] if window['start']<=r['date']<=window['end']]
            available=[r for r in points if r['ic'] is not None]
            result['windows'].append({**window,'expected_sessions':len(points),'available_ic_sessions':len(available),
              'status':'AVAILABLE_DIAGNOSTIC' if available else 'UNKNOWN','reason':None if available else 'NO_VALID_CROSS_SECTIONS',
              'mean_daily_ic':str(sum((Decimal(r['ic']) for r in available),Decimal(0))/len(available)) if available else None,
              'mean_daily_rank_ic':str(sum((Decimal(r['rank_ic']) for r in available),Decimal(0))/len(available)) if available else None,
              'registered_predictions':sum(r['registered_predictions'] for r in points),'mature_labels':sum(r['mature_labels'] for r in points)})
    available=sum(p['status']=='AVAILABLE_DIAGNOSTIC' for p in result['daily'])
    result['summary']={'available_ic_sessions':available,'unknown_ic_sessions':len(axis)-available,'total_sessions':len(axis),'no_window_selection':True}
    result.update(status='AVAILABLE_DIAGNOSTIC' if available else 'UNKNOWN',reason=None if available else 'NO_VALID_CROSS_SECTIONS')
    return result
