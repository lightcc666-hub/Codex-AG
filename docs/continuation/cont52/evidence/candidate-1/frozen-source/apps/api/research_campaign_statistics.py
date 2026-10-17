"""Fixed-denominator nominal intervals; no calibrated p values or promotion claims."""
from __future__ import annotations
import numpy as np
from .core import digest
from .comparison_evaluation import BootstrapSpec

ARMS = ('candidate_none', 'candidate_max_holding', 'candidate_drawdown')


def nominal_interval(statistics, m, alpha=.05):
    if type(m) is not int or m < 1: raise ValueError('positive frozen family size required')
    values = np.asarray(statistics, dtype=float)
    if values.ndim != 1 or not len(values) or not np.isfinite(values).all(): raise ValueError('finite samples required')
    tail = alpha / (2 * m)
    lo, hi = np.quantile(values, [tail, 1-tail], method='linear')
    return {'lower': str(float(lo)), 'upper': str(float(hi)), 'tail_probability': str(tail),
            'nominal_confidence': str(1-alpha/m)}


def _interval(values, controls, spec, m, statistic):
    n = len(values); need = max(spec.minimum_sessions, 2*spec.block_length)
    if n < need: return {'status': 'INSUFFICIENT_SAMPLE', 'sample_size_sessions': n, 'required_sessions': need, 'interval': None}
    a = np.asarray(values, dtype=float); b = np.asarray(controls, dtype=float)
    if a.shape != b.shape or not np.isfinite(a).all() or not np.isfinite(b).all():
        return {'status': 'UNAVAILABLE', 'reason': 'PAIRED_VALUES_INVALID', 'interval': None}
    rng = np.random.default_rng(spec.seed); samples = []
    for _ in range(spec.repetitions):
        starts = rng.integers(0, n, size=(n+spec.block_length-1)//spec.block_length)
        ix = np.concatenate([(np.arange(spec.block_length)+s)%n for s in starts])[:n]
        samples.append(float(np.prod(1+a[ix])-np.prod(1+b[ix])) if statistic == 'COMPOUND_RETURN_DIFFERENCE'
                       else float(np.mean(a[ix]-b[ix])))
    return {'status': 'DIAGNOSTIC_ONLY', 'sample_size_sessions': n, 'interval': nominal_interval(samples, m),
            'resample_sha256': digest(samples), 'nominal_tail_expected_resamples': str(spec.repetitions*.05/(2*m)),
            'warnings': ['UNCALIBRATED_FAMILYWISE_COVERAGE', 'FINITE_BOOTSTRAP_TAIL_RESOLUTION'],
            'point_estimate': str(float(np.prod(1+a)-np.prod(1+b))) if statistic == 'COMPOUND_RETURN_DIFFERENCE' else str(float(np.mean(a-b)))}


def _comparison(content, arm_id, spec, m):
    arms = {a['arm_id']: a for a in content['arms']}
    target, control = arms.get(arm_id), arms.get('universe_equal_weight_none')
    if target is None or control is None or target['status'] != 'COMPLETED' or control['status'] != 'COMPLETED':
        return {'status': 'UNAVAILABLE', 'reason': 'ARM_OR_CONTROL_FAILED', 'interval': None}
    am, bm = target['metrics'], control['metrics']
    if not am['coverage']['strict_valuation_eligible'] or not bm['coverage']['strict_valuation_eligible']:
        return {'status': 'UNAVAILABLE', 'reason': 'MISSING_OR_APPROXIMATE_VALUATION', 'interval': None}
    ap, bp = am['evaluation']['unit_nav_points'], bm['evaluation']['unit_nav_points']
    axis = [p['date'] for p in ap]
    if axis != [p['date'] for p in bp] or len(axis) != len(set(axis)) or axis != sorted(axis):
        return {'status': 'UNAVAILABLE', 'reason': 'SESSION_AXES_DIFFER', 'interval': None}
    result = _interval([float(p['daily_return']) for p in ap], [float(p['daily_return']) for p in bp], spec, m, 'COMPOUND_RETURN_DIFFERENCE')
    return {**result, 'statistic': 'COMPOUND_RETURN_DIFFERENCE', 'unit': 'RETURN_RATIO', 'direction': 'HIGHER',
            'sample_axis_sha256': digest(axis)}


def _walkforward(content, spec, m):
    daily = {}; seen = set(); prior_dates = set()
    for fold in content['folds']:
        if fold['status'] != 'COMPLETED' or not fold.get('diagnostics'):
            return {'status': 'UNAVAILABLE', 'reason': 'FOLD_FAILED', 'interval': None}
        constant = fold['diagnostics']['train_mean']['constant_prediction']
        fold_dates = set()
        for p in fold['predictions']:
            key = (p['date'], p['symbol'])
            if key in seen: return {'status': 'UNAVAILABLE', 'reason': 'DUPLICATE_FORECAST_SAMPLE', 'interval': None}
            seen.add(key); fold_dates.add(p['date'])
            daily.setdefault(p['date'], []).append((p['score']-p['label'])**2-(constant-p['label'])**2)
        if prior_dates.intersection(fold_dates):
            return {'status': 'UNAVAILABLE', 'reason': 'FOLD_SESSION_AXES_OVERLAP', 'interval': None}
        prior_dates.update(fold_dates)
    axis = sorted(daily); values = [float(np.mean(daily[d])) for d in axis]
    result = _interval(values, [0.]*len(values), spec, m, 'MEAN_DAILY_MSE_DIFFERENCE')
    return {**result, 'statistic': 'MEAN_DAILY_CROSS_SECTIONAL_MSE_DIFFERENCE', 'unit': 'SQUARED_LABEL', 'direction': 'LOWER',
            'sample_axis_sha256': digest(axis), 'scope': 'PREDICTIVE_DIAGNOSTICS_NOT_TRADABLE_PROFIT'}


def evaluate(protocol, summary, reports):
    spec = BootstrapSpec.model_validate(protocol['spec']['uncertainty']); m = summary['hypothesis_count']
    indexed = {r['job_id']: r['report'] for r in reports}; rows = []
    for member in summary['members']:
        attempts = [a for a in member['attempts'] if a['token']['run_kind'] in {'PRIMARY', 'DEVELOPMENT'}]
        attempt = attempts[0] if attempts else None
        report = indexed.get(attempt['job_id']) if attempt else None
        hypotheses = ARMS if member['family'] == 'COMPARISON' else ('pooled_prediction_mse',)
        for hypothesis in hypotheses:
            base = {'hypothesis_id': member['member_id'] + ':' + hypothesis, 'member_id': member['member_id'],
                    'family_size': m, 'raw_p': None, 'adjusted_p': None, 'decision': 'INCONCLUSIVE',
                    'report_id': report['id'] if report else None}
            if report is None:
                result = {'status': 'UNAVAILABLE', 'reason': 'MEMBER_NOT_RUN' if attempt is None else attempt['status'], 'interval': None}
            else:
                try:
                    result = (_comparison(report['content'], hypothesis, spec, m) if member['family'] == 'COMPARISON'
                              else _walkforward(report['content'], spec, m))
                except (KeyError, TypeError, ValueError, OverflowError):
                    result = {'status': 'UNAVAILABLE', 'reason': 'INVALID_DIAGNOSTIC_INPUT', 'interval': None}
            if spec.block_length < protocol['spec']['horizon']:
                result = {**result, 'warnings': result.get('warnings', []) + ['BLOCK_LENGTH_BELOW_LABEL_HORIZON_OVERLAP_NOT_RESOLVED']}
            rows.append({**base, **result})
    return {'method': 'BONFERRONI_NOMINAL_BLOCK_BOOTSTRAP_DIAGNOSTIC', 'family_size': m, 'rows': rows,
            'family_status': 'COMPLETE_DIAGNOSTICS' if all(r['status'] == 'DIAGNOSTIC_ONLY' for r in rows) else 'INCOMPLETE',
            'decision': 'INCONCLUSIVE', 'validated_significance_test': False, 'selection_performed': False,
            'rationale': 'Nominal quantiles do not establish calibrated familywise coverage or causal effects.'}
